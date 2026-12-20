/**
 * Owner notices about the month's proposal spending (docs/drafts/cost-controls/plan.md §6.3):
 * 50% and 80% of MONTHLY_BUDGET_USD, the first request refused by the budget (100%), and each
 * budget incident. The shares are sent at most once per month; an incident at most once, keyed by its
 * settlement (`incident:<settlement id>`, under that settlement's month), so a second incident in the
 * same month is told too.
 *
 * The mail holds only the month, the spent and held amounts, the budget and what happens
 * next: never research content, device hashes or users' addresses. Sending runs after the
 * response (waitUntil); a failure or a missing mail configuration never affects the request.
 */
import type { Mailer } from "./mail";
import type { NoticeThreshold, Store } from "./store";

/**
 * A claim without `sent_at` is taken again after this: a send that failed, or one that never
 * finished (the Worker stopped mid-send). It also spaces the retries of a failing mail provider.
 */
export const NOTICE_STALE_MS = 10 * 60_000;
export const NOTICE_SHARES: readonly (readonly [NoticeThreshold, number])[] = [["50", 0.5], ["80", 0.8]];

export interface NoticeContext {
  store: Store;
  /** Null when sending is not configured: nothing is claimed, so a later occasion can still send. */
  mailer: Mailer | null;
  owner: string | null;
  budget: number;
  month: string;
  now: number;
}

const usd = (value: number) => `${value.toFixed(2)} USD`;
const DEPLOYMENT_DOC = "docs/proposal-deployment.md";

export function noticeMessage(threshold: NoticeThreshold, month: string, spent: number, held: number, budget: number) {
  const figures = `対象の月: ${month}（UTC）\n使用額（精算済み）: ${usd(spent)}\n確保中（応答を待つ依頼の最大見積もり）: ${usd(held)}\n`
    + `月の予算（MONTHLY_BUDGET_USD）: ${usd(budget)}\n\n`;
  if (threshold === "50" || threshold === "80") {
    return {
      subject: `Cytellect 解析提案：今月の予算の ${threshold}% に達しました`,
      text: `解析提案の今月の使用額（精算済みと確保中の合計）が、月の予算の ${threshold}% に達しました。\n\n${figures}`
        + "予算に達すると、翌月 1 日（UTC）まで新しい依頼を受け付けません。内訳は管理ページで確認できます。\n",
    };
  }
  if (threshold === "100") {
    return {
      subject: "Cytellect 解析提案：今月の予算に達し、依頼を止めています",
      text: `解析提案の今月の使用額が月の予算に達したため、新しい依頼を受け付けていません。\n\n${figures}`
        + "翌月 1 日（UTC）に再開します。それより前に再開するには、月の予算の見直しが必要です。"
        + `手順は ${DEPLOYMENT_DOC} の「Production budget and reconciliation」にあります。\n`,
    };
  }
  return {
    subject: "Cytellect 解析提案：見積もりを超えた使用を検出し、依頼を止めています",
    text: `見積もりを超えた使用を検出したため、解析提案のすべての依頼を止めています。\n\n${figures}`
      + "運営者が台帳を照合して事案を解消するまで、依頼は止まったままです。"
      + `手順は ${DEPLOYMENT_DOC} の「Production budget and reconciliation」にあります。\n`,
  };
}

/**
 * Sends one notice unless it was already sent (or is being sent) under its key; true when this call sent it.
 * The key's month is the current month, or for an incident the month of its settlement. The figures are always
 * the current month's.
 */
export async function sendNotice(ctx: NoticeContext, threshold: NoticeThreshold, keyMonth = ctx.month): Promise<boolean> {
  if (!ctx.mailer || !ctx.owner) return false;
  if (!(await ctx.store.claimNotice(keyMonth, threshold, ctx.now, NOTICE_STALE_MS))) return false;
  try {
    const { spent, held } = await ctx.store.monthUsage(ctx.month);
    await ctx.mailer.send({ to: ctx.owner, ...noticeMessage(threshold, ctx.month, spent, held, ctx.budget) });
  } catch {
    // Left unsent and still claimed: the claim goes stale after NOTICE_STALE_MS, so a failing mail
    // provider is called at most once per notice in that time, however many requests come.
    return false;
  }
  await ctx.store.noticeSent(keyMonth, threshold, ctx.now);
  return true;
}

/** The notice of the oldest open budget incident, once per incident; false when none is open or it was sent. */
export async function sendIncidentNotice(ctx: NoticeContext): Promise<boolean> {
  if (!ctx.mailer || !ctx.owner) return false;
  const incident = await ctx.store.oldestOpenIncident();
  return incident ? sendNotice(ctx, `incident:${incident.id}`, incident.month) : false;
}

/** After a settlement: the shares reached by settled plus held spend, and an open incident. */
export async function noticesAfterSettlement(ctx: NoticeContext): Promise<void> {
  if (!ctx.mailer || !ctx.owner) return;
  const { spent, held } = await ctx.store.monthUsage(ctx.month);
  for (const [threshold, share] of NOTICE_SHARES) {
    if (spent + held >= share * ctx.budget) await sendNotice(ctx, threshold);
  }
  await sendIncidentNotice(ctx);
}

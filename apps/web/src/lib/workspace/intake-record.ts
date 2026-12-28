/** The images that a comparison saved by an earlier version counts as technical missing data (#284 W1): files that it could
 * not read were rows of the selection without a field. Every count comes from the saved rows; nothing is estimated. */
import type {IntakeRecord, SelectionEntry} from "./api-adapter";
import type {ExperimentDesign} from "./experiment-design";
import {refusalReason} from "./intake-reasons";

/** The bit depth that was refused as an image: a 32-bit integer label image (a mask), or an image with values of another
 * type, which had been found unreadable before it was sent (`stage: "inspect"`). */
const BIT_DEPTH_CODE = "region_image_bit_depth_unsupported";
const isMask = (intake:IntakeRecord|undefined):boolean => intake?.code === BIT_DEPTH_CODE && intake.stage !== "inspect";

export interface MissingImages {group:string; run:string|null; reason:string; count:number}

/**
 * The images that never became a field, by the group and run the researcher chose and by reason, from the selection
 * saved with a comparison. They are technical missing data: counted, never excluded by hand (#284 decision 2). A mask
 * (a 32-bit label image) is not missing data and is not counted. Rows that were removed are absent.
 */
export function missingImages(selection:{entries:readonly SelectionEntry[]}|null|undefined, design:ExperimentDesign|null|undefined):MissingImages[] {
  const groups = new Map((design?.groups ?? []).map(group => [group.id, group.label]));
  const runs = new Map((design?.runs ?? []).map(run => [run.id, run.label]));
  const counted = new Map<string, MissingImages>();
  for (const entry of selection?.entries ?? []) {
    if (entry.field_id) continue;
    const intake = entry.intake;
    if (isMask(intake)) continue;
    const group = intake?.target ? groups.get(intake.target.group_id) ?? "群の指定なし" : "群の指定なし";
    const run = intake?.target ? runs.get(intake.target.run_id) ?? null : null;
    const reason = !intake ? (entry.exclusion_reason ? `除外の理由：${entry.exclusion_reason}` : "理由の記録なし")
      : refusalReason(intake.state === "pending" ? null : intake.code ?? null);
    const key = `${group}\u0000${run ?? ""}\u0000${reason}`;
    const value = counted.get(key) ?? {group, run, reason, count: 0};
    value.count += 1;counted.set(key, value);
  }
  return [...counted.values()];
}

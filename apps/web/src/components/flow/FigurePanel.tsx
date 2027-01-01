"use client";
import {useMemo, useState} from "react";
import type {AxisGroup, Live} from "@/lib/flow/figure";
import type {Measure} from "@/lib/flow/measures";
import {basisOf, wordsOf, type Line, type Missing} from "@/lib/flow/words";
import {errorCodeMessage} from "@/lib/api";
import type {KeptFigure} from "@/lib/flow/save-figure";
import {ComparisonFigure, SmallFigure} from "./ComparisonFigure";
import {Menu} from "./Menu";
import {PositiveLimit, limitHeight} from "./PositiveLimit";
import {SaveFigure} from "./SaveFigure";
import styles from "./flow.module.css";

export interface FigureProps {
  /** The measure of the figure and those beside it, each with its answer (null while it is on its way or has no value). */
  measures: readonly Measure[]; answers: ReadonlyArray<Live | string | null>;
  /** All measures in an order that stays, whichever of them is shown. */
  offered: readonly Measure[];
  groups: readonly AxisGroup[]; runs: readonly string[];
  /** The height that the figure may take, so that what stands below it is seen as well. */
  height: number;
  /** The images that are not in the figure, and why. */
  missing: Missing;
  /** Images whose nuclei were found. */
  measured: number;
  /** It stays while the images are measured in another way: what is said of it, and how many of them are still to come. */
  before?: {text: string; waiting: number} | null;
  /** ``waiting``: how many images are not measured yet. */
  waiting: number; pending: boolean; error: string;
  /** The answer is one of a part of the images: it was asked for before the last ones were measured. */
  part: boolean;
  /** What the researcher left out, in words, and the way to these images. */
  out: {text: string; onShow: () => void} | null;
  /** Nothing can be measured before the researcher says which colour shows the nuclei. */
  asking: boolean;
  /** How the images were read, where it changes the brightness: 「Z 14 枚の合計」. */
  note: string | null;
  selected: string | null; imageName: (field: string) => string; onImage: (field: string, region: number | null) => void;
  /** Where the slider of the positive nuclei stands, and what moving it does. */
  shift: number; onShift: (shift: number, moving: boolean) => void;
  /** What is compared with what, from three groups on: `chosen` when the researcher said so. Null for fewer. */
  pairs: {chosen: boolean; control: boolean; onToggle: (one: string, other: string) => void; onAll: (() => void) | null; onBack: () => void} | null;
  /** Makes the figure of the screen one that is kept. */
  onKeep: (live: Live) => Promise<KeptFigure>;
  onMeasure: (key: string) => void; onAction: (line: Line) => void;
}

function Lines({lines, onAction}: {lines: readonly Line[]; onAction: FigureProps["onAction"] | null}) {
  return <ul className={styles.lines}>{lines.map((line, index) => {const {text, action} = line;return <li key={index}>{text}
    {action && onAction && <button type="button" className={styles.button} onClick={() => onAction(line)}>{action === "two" ? "いま出す" : action === "failed" ? "画像を見る" : action === "others" ? "外す" : action === "again" ? "検出し直す" : "画像を選ぶ"}</button>}</li>;})}</ul>;
}

/** While images are still measured, the points and means that there are: an interval or a p value of a part would only change again. */
const inPart = (live: Live): Live => ({...live, comparisons: [], omnibus: null, notes: [], legend: [], left_out: [], means: live.means.map(own => ({...own, ci_low: null, ci_high: null})), brackets: [], changes: live.spec.conditions.length > 2 && !live.spec.contrasts?.length ? [] : live.changes});

/** What came out: the figure of one measure, its words, and the other measures as small figures to choose from. */
export function FigurePanel({measures, offered, answers, groups, runs, height, missing, measured, waiting, asking, pending, part, out, error, selected, imageName, onImage, onMeasure, onAction, onKeep, note, shift, onShift, pairs, before = null}: FigureProps) {
  const [first, ...others] = measures, live = answers[0], partial = waiting > 0 || part, shown = useMemo(() => live && typeof live === "object" ? partial ? inPart(live) : live : null, [live, partial]), words = shown && wordsOf(shown, partial ? {} : missing);
  // The pairs are chosen in the figure: two groups one after the other. `first` is the one that waits for its other one.
  const [picking, setPicking] = useState<{first: string | null} | null>(null), choosing = pairs && !partial ? picking : null;
  const pick = (condition: string) => {
    if (!choosing?.first) setPicking({first: condition});
    else {if (choosing.first !== condition) pairs!.onToggle(choosing.first, condition);setPicking({first: null});}
  };
  if (asking) return <section className={styles.panel} aria-label="図"><p className={styles.nothing}>核の画像を選ぶと、図が出る</p></section>;
  const how = first && "channel_id" in first.selection && first.selection.channel_id ? [note, shown && basisOf(shown)].filter(Boolean).join("、") : "";
  const left = out && <p className={styles.leftOut}>{out.text}<button type="button" className={styles.button} onClick={out.onShow}>画像を見る</button></p>;
  return <section className={styles.panel} aria-label="図">
    <header className={styles.title}><h2>{others.length && !before ? <Menu className={styles.measure} label={first.title} choices={offered.map(({key, title}) => ({key, label: title, chosen: key === first.key, onChoose: () => {if (key !== first.key) onMeasure(key);}}))}/> : first?.title ?? "図"}</h2>{how && <span>{how}</span>}<p role="status">{before ? `測定中：残り ${before.waiting} 枚` : waiting ? `測定中：残り ${waiting} 枚` : pending ? "更新中" : ""}</p>
      {shown && !partial && !before && <SaveFigure live={shown} behind={pending} title={first.title} onKeep={onKeep}/>}</header>
    {before && <p className={styles.before} role="status">{before.text}</p>}
    {shown ? <ComparisonFigure live={shown} height={Math.min(420, shown.positive ? Math.max(260, height - limitHeight(shown.positive)) : height)} groups={groups} label={`${first.title}。${words!.headline}`} selected={selected} imageName={imageName} onImage={onImage} picking={choosing && {first: choosing.first, onPick: pick}}/>
      : <p className={styles.nothing}>{typeof live === "string" ? errorCodeMessage(live) : error || (waiting ? "測った画像から、点が出る" : !measured && missing.unmeasured?.length ? "どの画像でも、輪郭を検出できなかった。画像を開くと、理由が出る" : pending || measures.length ? "図を作っている" : "測った画像がまだない")}</p>}
    {!words && left}
    {/* What stands below an earlier figure is about that one, and there is nothing to be done with it. */}
    {words && <div className={styles.words}>
      {words.headline && <p className={styles.headline}>{words.headline}</p>}
      {words.changes.length > 0 && <table className={styles.changes}><caption>{words.against ? `${words.against} との比較` : "比べた組"}{words.untested && `（${words.untested}）`}</caption><tbody>
        {words.changes.map(({name, text, p}) => <tr key={name}><th scope="row">{name}</th><td>{text}</td><td>{p}</td></tr>)}</tbody></table>}
      {pairs && !partial && !before && (choosing ? <div className={styles.pairs} role="group" aria-label="比べる組" onKeyDown={event => {if (event.key === "Escape") {event.stopPropagation();setPicking(null);}}}>
        <p role="status">{choosing.first ? `「${groups.find(({condition}) => condition === choosing.first)?.label ?? choosing.first}」と比べる群を押す` : "図の群を 2 つ押すと、その組を比べる。もう一度押すと、比べない"}</p>
        {pairs.chosen && <button type="button" className={styles.button} onClick={() => {setPicking({first: null});pairs.onBack();}}>{pairs.control ? "対照との比較に戻す" : "選んだ組を消す"}</button>}
        {pairs.onAll && <button type="button" className={styles.button} onClick={() => {setPicking({first: null});pairs.onAll!();}}>すべての組を比べる</button>}
        <button type="button" className={styles.main} onClick={() => setPicking(null)}>終わる</button>
      </div> : <button type="button" className={`${styles.button} ${styles.toPairs}`} onClick={() => setPicking({first: null})}>比べる組を選ぶ</button>)}
      <p>{words.points}{selected !== null && shown!.images.includes(selected) && "。縁のある点：開いた画像"}</p>
      {!before && left}
      <Lines lines={words.lines} onAction={before ? null : onAction}/>
      {words.more.length > 0 && <details><summary>ほか {words.more.length} つ</summary><Lines lines={words.more} onAction={before ? null : onAction}/></details>}
      {!before && shown!.legend.length > 0 && <details className={styles.legend}><summary>図の説明（論文用、英語）</summary><p lang="en">{shown!.legend.map(sentence => /[.!?]$/.test(sentence) ? sentence : `${sentence}.`).join(" ")}</p></details>}
    </div>}
    {shown?.positive && !before && <PositiveLimit positive={shown.positive} runs={runs} shift={shift} onShift={onShift}/>}
    {others.length > 0 && !before && <div className={styles.others}><h3>ほかに測れるもの</h3><div>{others.map((measure, index) => {
      const own = answers[index + 1];
      return <button type="button" key={measure.key} onClick={() => onMeasure(measure.key)}><span>{measure.title}</span>{own && typeof own === "object" ? <SmallFigure live={own} groups={groups}/> : <span className={styles.none}>{typeof own === "string" ? "値がない" : ""}</span>}</button>;
    })}</div></div>}
  </section>;
}

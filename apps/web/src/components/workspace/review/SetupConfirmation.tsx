"use client";
import {useState} from "react";
import type {ExperimentDesign} from "@/lib/workspace/experiment-design";
import {groupingText, pixelSizeText, setupChoice, type CalibrationItem, type GroupingItem, type NuclearItem, type SetupChoice} from "@/lib/workspace/setup-confirmation";
import styles from "./connected-workspace.module.css";

interface Props {
  nuclear: readonly NuclearItem[];
  grouping: GroupingItem | null;
  design: ExperimentDesign | null;
  /** Under a run request: its target fields (「対象：全視野 · 18 視野」) and metric (「指標：…」). */
  run?: {target: string; metric?: string | null} | null;
  busy: boolean;
  /** Saves the choice; under a run request it then applies the answer's settings and runs it. */
  onConfirm: (choice: SetupChoice) => void;
  /** Where each item is changed beyond the card: 染色対応 and 実験 (named apart from the toolbar's own buttons). */
  onPlace?: (place: "channels" | "experiment") => void;
  /** Hides the card for now (right after adding images); the experiment table still offers the suggestions. */
  onLater?: () => void;
  /** The pixel size the files record, offered for confirmation (plan section 13.14); unticked by default. */
  calibration?: CalibrationItem | null;
}

/** Whether anything is left to confirm: the card is shown only then (#317 B1, B2). */
export function confirmationNeeded(nuclear: readonly NuclearItem[], grouping: GroupingItem | null): boolean {
  return nuclear.length > 0 || grouping !== null;
}

/** The one action: 「確認して実行」 under a run request, 「確認して適用」 otherwise. */
export const confirmLabel = (run: boolean) => run ? "確認して実行" : "確認して適用";

/** What is still to choose, as one sentence (UC-03): 「実行には、対照の群の選択が必要です。」. */
export function missingText(nuclear: readonly NuclearItem[], chosen: Readonly<Record<string, string>>, grouping: GroupingItem | null, control: string, run: boolean): string {
  const missing = [
    nuclear.some(item => !(item.fixed ? item.proposed : chosen[item.fieldId] ?? item.proposed)) ? "核染色" : "",
    grouping?.controlChoice && !grouping.controlChoice.includes(control) ? "対照の群" : "",
  ].filter(Boolean);
  return missing.length ? `${run ? "実行" : "適用"}には、${missing.join("と")}の選択が必要です。` : "";
}

/**
 * The one confirmation before a run (#317 B1, B2): the nuclear stain, the runs and groups, the control group and, under
 * a run request, its target fields and metric. The same card stands right after adding images (「確認して適用」) and
 * under an AI run request (「確認して実行」); once saved, nothing is left to confirm and it is not shown again. It saves
 * nothing by itself: the proposals are shown, and only the researcher's button saves them.
 */
export function SetupConfirmation({nuclear, grouping, design, run = null, busy, onConfirm, onPlace, onLater, calibration = null}: Props) {
  const [chosen, setChosen] = useState<Record<string, string>>({}), [control, setControl] = useState("");
  const [statements, setStatements] = useState({independence: false, acquisition: false});
  const [pixelSize, setPixelSize] = useState(false);
  const base = setupChoice(nuclear, chosen, design, grouping, control, statements);
  const choice = base && {...base, calibration: pixelSize ? calibration : null};
  const missing = missingText(nuclear, chosen, grouping, control, !!run);
  return <div className={styles.setupConfirmation} role="group" aria-label="確認">
    <h3>確認</h3>
    <dl>
      {nuclear.map(item => {
        const value = item.fixed ? item.proposed : chosen[item.fieldId] ?? item.proposed;
        const label = nuclear.length > 1 ? `核染色（${item.fields} 視野）` : "核染色";
        return <div key={item.fieldId}>
          <dt>{label}</dt>
          <dd>{item.fixed ? item.channels.find(channel => channel.id === value)?.label ?? value
            : <select aria-label={label} disabled={busy} value={value} onChange={event => setChosen(previous => ({...previous, [item.fieldId]: event.target.value}))}>
              <option value="">未選択</option>
              {item.channels.map(channel => <option key={channel.id} value={channel.id}>{channel.label}</option>)}
            </select>}
          {item.basis && value === item.proposed && <small> · {item.basis}</small>}</dd>
        </div>;
      })}
      {grouping && <div><dt>群と実験回</dt><dd>{groupingText(grouping)}<small> · {grouping.basis}</small></dd></div>}
      {grouping?.controlChoice && <div><dt>対照の群</dt><dd>
        <select aria-label="対照の群" disabled={busy} value={control} onChange={event => setControl(event.target.value)}>
          <option value="">未選択</option>
          {grouping.controlChoice.map(label => <option key={label} value={label}>{label}</option>)}
        </select></dd></div>}
      {/* The two statements a comparison needs (S10), as 実験 words and explains them; unticked by default. */}
      {grouping && <div><dt>宣言</dt><dd className={styles.setupStatements}>
        <label title="別々に播種・処理・染色した実験回。日付やプレートの違いだけでは独立とは限りません。"><input type="checkbox" disabled={busy} checked={statements.independence}
          onChange={event => setStatements(previous => ({...previous, independence: event.target.checked}))}/>各実験回は独立に行った</label>
        <label title="輝度と画素数：全視野で同じ撮影設定（露光・ゲイン・対物レンズ・画素の大きさ）。面積（µm²）：画素の大きさを較正済み。"><input type="checkbox" disabled={busy} checked={statements.acquisition}
          onChange={event => setStatements(previous => ({...previous, acquisition: event.target.checked}))}/>群の間で撮影・画素条件を比べられる</label>
      </dd></div>}
      {/* Areas read in µm² once the pixel size is confirmed (M-02); unticked, they stay in pixels. */}
      {calibration && <div><dt>画素の大きさ</dt><dd className={styles.setupStatements}>
        <label title="撮影の記録（顕微鏡のソフトや撮影条件の記録）と照合してください。確認すると、面積を µm² で示します。"><input type="checkbox" disabled={busy} checked={pixelSize}
          onChange={event => setPixelSize(event.target.checked)}/>{pixelSizeText(calibration)}（OME の記録）を撮影の記録で確認した</label></dd></div>}
      {run && <div><dt>対象</dt><dd>{run.target}</dd></div>}
      {run?.metric && <div><dt>指標</dt><dd>{run.metric}</dd></div>}
    </dl>
    {missing && <p role="status">{missing}</p>}
    <div className={styles.messageActions}>
      <button type="button" disabled={busy || !choice} onClick={() => choice && onConfirm(choice)}>{confirmLabel(!!run)}</button>
      {onPlace && nuclear.length > 0 && <button type="button" disabled={busy} onClick={() => onPlace("channels")}>染色対応で変える</button>}
      {onPlace && grouping && <button type="button" disabled={busy} onClick={() => onPlace("experiment")}>実験で変える</button>}
      {onLater && <button type="button" disabled={busy} onClick={onLater}>後で</button>}
    </div>
  </div>;
}

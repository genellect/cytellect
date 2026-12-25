import {useRef} from "react";
import type {IntakeOutcome, IntakeRow} from "@/lib/workspace/use-workspace-runtime";
import {intakeReason, namesText} from "@/lib/workspace/intake-record";
import {SELECTABLE, type RefusedFile} from "@/lib/workspace/intake-reasons";
import {RefusedImages} from "./RefusedImages";
import styles from "./connected-workspace.module.css";
import intake from "./intake.module.css";

interface Props {
  /** Saved rows of images that did not become a field: they stay named after a restart. */
  rows: IntakeRow[];
  /** The last addition: conflicts, copies and files that are not images (no saved row; gone after a reload). */
  outcome: IntakeOutcome | null;
  disabled: boolean;
  onReplace: (entry: string, files: File[]) => void;
  onCancel: (entry: string) => void;
  onSeparate: (id: string) => void;
  onChoose: () => void;
  /** Opens 「画像の保存のしかた」. */
  onGuide: () => void;
}

/**
 * The 取込 list (#284 W1): the images that were not registered by reason, with what to do next. The app records why; the
 * researcher is never asked for a reason, and a row never blocks the comparison (decision 2). A row is replaced by
 * choosing all of its files again (the refusal does not name the file), or removed with 記録から削除.
 */
export function UnfinishedImports({rows, outcome, disabled, onReplace, onCancel, onSeparate, onChoose, onGuide}: Props) {
  const input = useRef<HTMLInputElement>(null), replacing = useRef<string | null>(null);
  const replace = (entry: string) => {replacing.current = entry; input.current?.click();};
  const refused: Array<RefusedFile & {row?: IntakeRow}> = [
    ...rows.filter(row => !row.mask).map(row => ({id: row.entry, name: row.state === "legacy" ? "名前の記録なし" : namesText(row.names), code: row.state === "rejected" ? row.code : null, row})),
    ...(outcome?.rejected ?? []).filter(item => !item.entry).map(item => ({id: item.names.join(), name: namesText(item.names), code: item.code})),
    ...(outcome?.skipped ?? []).map(item => ({id: item.name, name: item.name}))];
  const listed = rows.some(row => row.mask) || !!outcome && outcome.held.length + outcome.duplicates.length > 0;
  return <>
    {refused.length > 0 && <RefusedImages title="登録していない画像" files={refused} onGuide={onGuide} actions={({name, row}) => row && <>
      {row.state !== "legacy" && <button type="button" disabled={disabled} aria-label={`${name} を差し替え`} onClick={() => replace(row.entry)}>差し替え</button>}
      <button type="button" disabled={disabled} aria-label={`${name} を記録から削除`} onClick={() => onCancel(row.entry)}>記録から削除</button></>}/>}
    {listed && <h2 className={intake.savedHeading}>確認する画像</h2>}
    {listed && <ul className={styles.intakeSaved} aria-label="確認する画像">
    {rows.filter(row => row.mask).map(row => <li key={row.entry} className={styles.unfinishedImport}>
      <span><strong>{namesText(row.names)}</strong>：{intakeReason(row.code)}</span>
      <span className={styles.intakeActions}><button type="button" disabled={disabled} onClick={() => onCancel(row.entry)}>記録から削除</button></span>
    </li>)}
    {outcome?.held.map(item => <li key={item.names.join()} className={styles.unfinishedImport}>
      <span><strong>{namesText(item.names)}</strong>：要確認 · 同じ視野・チャンネルに 2 枚</span>
      <span className={styles.intakeActions}><button type="button" disabled={disabled} onClick={onChoose}>画像を再選択</button></span>
    </li>)}
    {outcome?.duplicates.map(item => <li key={item.id} className={styles.unfinishedImport}>
      <span><strong>{item.name}</strong>：同一内容 · {item.sameAs}</span>
      <span className={styles.intakeActions}><button type="button" disabled={disabled} onClick={() => onSeparate(item.id)}>別の撮影として追加</button></span>
    </li>)}
    </ul>}
    <input hidden type="file" multiple accept={SELECTABLE} ref={input} data-testid="replace-input" onChange={event => {
      const entry = replacing.current, files = Array.from(event.target.files ?? []);replacing.current = null;event.target.value = "";
      if (entry && files.length) onReplace(entry, files);
    }}/>
  </>;
}

"use client";
import {useEffect, useId, useState, type ReactNode} from "react";
import {joinable, listedFields, type ChosenFiles, type ListedField} from "@/lib/workspace/intake-list";
import styles from "./field-marks.module.css";

const files = (field: ListedField) => field.items.filter(item => !item.ome).map(item => item.id);
const cellOf = (field: ListedField) => field.target ? `${field.target.run_id}\u0000${field.target.group_id}\u0000${field.target.sample ?? ""}` : "";

export interface FieldMarks {
  /** Whether there is another row that this one can go with. */
  open: (field: ListedField) => boolean;
  marked: (field: ListedField) => boolean;
  mark: (field: ListedField) => void;
  /** The row marked last, once two rows that can go together are marked: the action stands there, where the hand is. */
  last: string | null;
  join: () => void;
  split: (field: ListedField) => void;
  /** Takes back the last of either; null when there is none. */
  undo: (() => void) | null;
  /** The element of a row that takes the focus when the row the researcher acted on is gone. */
  id: (field: ListedField) => string;
}

/** The rows the researcher marks as the colours of one field, and the rows they take apart (F8). What they show with a
 * few files holds for all files of the list whose names are written alike, also for those chosen later: the list keeps
 * it (`ShownFields`), and registration follows it. */
export function useFieldMarks(items: ChosenFiles): FieldMarks {
  const prefix = useId(), [marks, setMarks] = useState<string[]>([]), [focus, setFocus] = useState<string | null>(null), shown = items.shown;
  const fields = listedFields(items).filter(field => files(field).length > 0), open = joinable(fields);
  const chosen = fields.filter(field => open.has(field.key) && files(field).every(id => marks.includes(id)));
  // A field belongs to one cell of the experiment.
  const together = chosen.length > 1 && new Set(chosen.map(cellOf).filter(Boolean)).size < 2;
  const rowOf = (item: string | undefined) => fields.find(field => field.items.some(value => value.id === item)), id = (field: ListedField) => `${prefix}${files(field)[0]}`;
  const target = focus ? rowOf(focus) : undefined, targetId = target && id(target);
  useEffect(() => {if (!focus) return;if (targetId) document.getElementById(targetId)?.focus();setFocus(null);}, [focus, targetId]);
  const act = (own: readonly string[], action: ((ids: readonly string[]) => void) | undefined) => {action?.(own);setMarks([]);setFocus(own[0]);};
  return {
    id, open: field => open.has(field.key),
    marked: field => chosen.some(value => value.key === field.key),
    mark: field => {const own = files(field);setMarks(value => own.every(item => value.includes(item)) ? value.filter(item => !own.includes(item)) : [...value.filter(item => !own.includes(item)), ...own]);},
    last: together ? rowOf(marks.findLast(item => chosen.some(field => files(field).includes(item))))!.key : null,
    join: () => act(chosen.flatMap(files), shown?.join),
    split: field => act(files(field), shown?.split),
    undo: shown?.decisions.length ? () => {shown.undo();setMarks([]);if (shown.decisions.length === 1) setFocus(fields[0] ? files(fields[0])[0] : null);} : null,
  };
}

/** The name of a field in its row, with its mark, and the action once this row completes the choice. */
export function MarkedName({marks, field}: {marks: FieldMarks; field: ListedField}): ReactNode {
  if (!files(field).length) return field.name;
  if (!marks.open(field)) return <span id={marks.id(field)} tabIndex={-1} className={styles.name}>{field.name}</span>;
  return <span className={styles.row}>
    <label className={styles.mark}><input id={marks.id(field)} type="checkbox" checked={marks.marked(field)} onChange={() => marks.mark(field)}/><span>{field.name}</span></label>
    {marks.last === field.key && <button type="button" className={styles.join} onClick={marks.join}>1 つの視野にまとめる</button>}
  </span>;
}

/** Takes the files of a row apart. */
export function SplitField({marks, field}: {marks: FieldMarks; field: ListedField}): ReactNode {
  return files(field).length > 1 && <button type="button" className={styles.split} aria-label={`${field.name} を分ける`} onClick={() => marks.split(field)}>分ける</button>;
}

/** 「元に戻す」 beside the line that counts the fields. */
export function UndoFields({marks}: {marks: FieldMarks}): ReactNode {
  return marks.undo && <button type="button" className={styles.undo} onClick={marks.undo}>元に戻す</button>;
}

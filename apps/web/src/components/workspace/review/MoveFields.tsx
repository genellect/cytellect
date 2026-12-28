"use client";
import {useMemo, useState} from "react";
import {unusedMarks} from "@/lib/workspace/assignment-suggestions";
import {assignEach, unassignField, type ExperimentDesign} from "@/lib/workspace/experiment-design";
import {FieldImage} from "./FieldImage";
import styles from "./experiment-setup.module.css";

interface Props {
  design: ExperimentDesign;
  fields: ReadonlyArray<{id: string; label: string; preview?: string; paths?: string[]}>;
  locked: boolean;
  onSave: (design: ExperimentDesign) => Promise<unknown>;
}

/**
 * Images that stand in a wrong group or run are moved together. What the names tell apart and the groups do not (P1, P2) is named here, and one
 * press on it picks the images that have it.
 */
export function MoveFields({design, fields, locked, onSave}: Props) {
  const [open, setOpen] = useState(false), [chosen, setChosen] = useState<ReadonlySet<string>>(new Set()), [text, setText] = useState("");
  const marks = useMemo(() => unusedMarks(fields.map(({id, paths}) => ({id, paths: paths ?? []})), design), [fields, design]);
  const runs = design.runs ?? [], there = fields.filter(({id}) => chosen.has(id)), wanted = text.normalize("NFKC").trim().toLowerCase();
  const shown = fields.filter(({id, label, paths}) => chosen.has(id) || !wanted || [label, ...paths ?? []].some(name => name.normalize("NFKC").toLowerCase().includes(wanted)));
  const place = (id: string) => {const own = design.fields?.[id];return [runs.find(run => run.id === own?.run_id)?.label, design.groups.find(group => group.id === own?.group_id)?.label].filter(Boolean).join(" · ");};
  const toggle = (ids: readonly string[]) => setChosen(previous => {const next = new Set(previous), all = ids.every(id => next.has(id));for (const id of ids) if (all) next.delete(id);else next.add(id);return next;});
  const move = (target: string) => {
    if (!target || !there.length) return;
    const [runId, groupId] = target.split("\u0000"), ids = there.map(({id}) => id);
    void onSave(groupId ? assignEach(design, ids.map(id => [id, {run_id: runId, group_id: groupId, sample: design.fields?.[id]?.sample ?? null}])) : ids.reduce(unassignField, design)).then(() => setChosen(new Set()));
  };
  return <section className={styles.move} aria-label="画像の移動">
    <p className={styles.recorded}>
      {marks.length > 0 && <>使わなかった印：{marks.slice(0, 12).map(({mark, ids}) => <button key={mark} type="button" className={styles.unused} disabled={locked} aria-pressed={open && ids.every(id => chosen.has(id))} onClick={() => {setOpen(true);toggle(ids);}}>{mark}</button>)}{marks.length > 12 && " など"} </>}
      <button type="button" className={styles.link} aria-expanded={open} disabled={locked && !open} onClick={() => {setOpen(!open);setChosen(new Set());}}>{open ? "閉じる" : "画像を移す"}</button>
    </p>
    {open && <div className={styles.unassigned}>
      <div className={styles.unassignedActions}>
        <label className={styles.inline}>検索<input type="search" value={text} onChange={event => setText(event.target.value)}/></label>
        {wanted && <button type="button" disabled={locked || !shown.length} onClick={() => toggle(shown.map(({id}) => id))}>すべて選択</button>}
        <label className={styles.inline}>{there.length} 視野の移動先<select aria-label="選択した視野の移動先" disabled={locked || !there.length} value="" onChange={event => move(event.target.value)}>
          <option value="">未選択</option>
          {runs.flatMap(run => design.groups.map(group => <option key={`${run.id}:${group.id}`} value={`${run.id}\u0000${group.id}`}>{run.label} · {group.label}</option>))}
          <option value="out">割り当てを外す</option>
        </select></label>
      </div>
      <table className={styles.unassignedTable}>
        <thead><tr><th scope="col"><span className={styles.hidden}>選択</span></th><th scope="col"><span className={styles.hidden}>縮小画像</span></th><th scope="col">視野</th><th scope="col">実験回 · 群</th></tr></thead>
        <tbody>{shown.map(({id, label, preview}) => <tr key={id}>
          <td><input type="checkbox" aria-label={`${label} を選択`} checked={chosen.has(id)} disabled={locked} onChange={() => toggle([id])}/></td>
          <td><FieldImage id={id} src={preview}/></td>
          <th scope="row">{label}</th><td>{place(id)}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </section>;
}

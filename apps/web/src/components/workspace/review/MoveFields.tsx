"use client";
import {useMemo, useState} from "react";
import {UNUSED, type UnusedMarks} from "@/lib/workspace/assignment-suggestions";
import {placesFor, type MoveTarget} from "@/lib/workspace/move-targets";
import type {ExperimentDesign} from "@/lib/workspace/experiment-design";
import {FieldImage} from "./FieldImage";
import styles from "./experiment-setup.module.css";

interface Props {
  design: ExperimentDesign;
  fields: ReadonlyArray<{id: string; label: string; preview?: string; paths?: string[]}>;
  /** What the names tell apart and the groups do not (P1, P2), read from all images of the workspace. */
  unused: readonly UnusedMarks[];
  locked: boolean;
  onSave: (design: ExperimentDesign) => Promise<unknown>;
}
/** As many marks as are shown at once. */
const MARKS = 24;

/**
 * Images that stand in a wrong group or run are moved together. The marks that the names have and the groups do not use are named here; one press on
 * one picks its images, and they go to another run, another group, or a new one that is called like the mark.
 */
export function MoveFields({design, fields, unused, locked, onSave}: Props) {
  const [open, setOpen] = useState(false), [chosen, setChosen] = useState<ReadonlySet<string>>(new Set()), [text, setText] = useState(""), [target, setTarget] = useState(""), [done, setDone] = useState("");
  const runs = design.runs ?? [], there = fields.filter(({id}) => chosen.has(id)), wanted = text.normalize("NFKC").trim().toLowerCase();
  const shown = fields.filter(({id, label, paths}) => chosen.has(id) || !wanted || [label, ...paths ?? []].some(name => name.normalize("NFKC").toLowerCase().includes(wanted)));
  const targets = useMemo(() => placesFor(design, [...chosen].filter(id => design.fields?.[id]), unused), [design, chosen, unused]), picked = targets.find(({key}) => key === target);
  // The same mark at two places of the names (1 for the mouse, 1 for the slice) is told apart by where it stands.
  const texts = unused.flatMap(({marks}) => marks.map(({mark}) => mark)), twice = new Set(texts).size < texts.length, total = texts.length;
  const listed = unused.map((own, index) => ({...own, marks: own.marks.slice(0, Math.max(0, MARKS - unused.slice(0, index).reduce((sum, {marks}) => sum + marks.length, 0)))})).filter(({marks}) => marks.length);
  const place = (id: string) => {const own = design.fields?.[id];return [runs.find(run => run.id === own?.run_id)?.label, design.groups.find(group => group.id === own?.group_id)?.label].filter(Boolean).join(" · ");};
  const pick = (ids: readonly string[]) => {setDone("");setChosen(previous => {const next = new Set(previous), all = ids.every(id => next.has(id));for (const id of ids) if (all) next.delete(id);else next.add(id);return next;});};
  const move = () => {
    if (!picked || !there.length || locked) return;
    const count = there.length;
    void onSave(picked.apply()).then(saved => {if (saved === false) return;setDone(picked.kind === "out" ? `${count} 視野の割り当てを外しました` : `${count} 視野を移しました：${picked.label}`);setChosen(new Set());setTarget("");});
  };
  const group = (kind: MoveTarget["kind"], label: string) => {const own = targets.filter(value => value.kind === kind);return own.length > 0 && <optgroup label={label}>{own.map(({key, label: name}) => <option key={key} value={key}>{name}</option>)}</optgroup>;};
  return <section className={styles.move} aria-label="画像の移動">
    <p className={styles.recorded}>
      {total > 0 && <>{UNUSED}：{listed.map(({where, marks}, index) => <span key={index} className={styles.unusedPlace} role="group" aria-label={where || undefined}>
        {twice && where && <span className={styles.where}>{where}</span>}
        {marks.map(({mark, ids}) => <button key={mark} type="button" className={styles.unused} disabled={locked} aria-pressed={open && ids.every(id => chosen.has(id))} onClick={() => {setOpen(true);pick(ids);}}>{mark}</button>)}
      </span>)}{total > MARKS && "など "}</>}
      <button type="button" className={styles.link} aria-expanded={open} disabled={locked && !open} onClick={() => {setOpen(!open);setChosen(new Set());setDone("");}}>{open ? "閉じる" : "画像を移す"}</button>
    </p>
    {open && <div className={styles.unassigned}>
      <div className={styles.unassignedActions}>
        <label className={styles.inline}>検索<input type="search" value={text} onChange={event => setText(event.target.value)}/></label>
        {wanted && <button type="button" disabled={locked || !shown.length} onClick={() => pick(shown.map(({id}) => id))}>すべて選択</button>}
        <label className={styles.inline}>移動先<select aria-label="選択した視野の移動先" disabled={locked} value={picked ? target : ""} onChange={event => {setTarget(event.target.value);setDone("");}}>
          <option value="">未選択</option>
          {group("run", "実験回だけを変える")}{group("group", "群だけを変える")}{group("both", "実験回と群")}{group("out", "割り当て")}
        </select></label>
        {/* It keeps the focus after the images are moved, so it is not taken out of use. */}
        <button type="button" aria-disabled={locked || !there.length || !picked} onClick={move}>移す（{there.length}）</button>
        <span role="status">{done}</span>
      </div>
      <div className={styles.moveList}><table className={styles.unassignedTable}>
        <thead><tr><th scope="col"><span className={styles.hidden}>選択</span></th><th scope="col"><span className={styles.hidden}>縮小画像</span></th><th scope="col">視野</th><th scope="col">実験回 · 群</th></tr></thead>
        <tbody>{shown.map(({id, label, preview}) => <tr key={id}>
          <td><input type="checkbox" aria-label={`${label} を選択`} checked={chosen.has(id)} disabled={locked} onChange={() => pick([id])}/></td>
          <td><FieldImage id={id} src={preview}/></td>
          <th scope="row">{label}</th><td>{place(id)}</td>
        </tr>)}</tbody>
      </table></div>
    </div>}
  </section>;
}

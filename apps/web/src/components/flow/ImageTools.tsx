"use client";
import {useMemo} from "react";
import {divideBy, namesOfParts, waysFor} from "@/lib/flow/divisions";
import {apart, moveTo, together, type Experiment} from "@/lib/flow/experiment";
import {readNames, type NamedImage} from "@/lib/flow/image-names";
import {Menu} from "./Menu";
import styles from "./flow.module.css";

interface Props {
  experiment: Experiment;
  /** The images that are ticked, or the one that is open. */
  targets: readonly string[];
  /** All images that are used, with their folders and days: what can divide the targets is read from them. Empty while some are still to come. */
  images: readonly NamedImage[];
  onChange: (next: Experiment) => void; onLeave: () => void;
  /** The targets are colours of one place that were saved apart: they become one image, and all `places` that are named alike. */
  joining: {places: number; onJoin: () => void} | null;
}
const FROM = {folder: "フォルダー", name: "名前", day: "撮った日"}, MOST = 4;

/** What can be done with images: another group, another run, one field of several, or out of the figure. */
export function ImageTools({experiment, targets, images, onChange, onLeave, joining}: Props) {
  const {groups, units = [], fields, unit} = experiment, animal = unit === "animal", none = !targets.length;
  const ways = useMemo(() => images.length && targets.length ? waysFor(targets, images, experiment, readNames(images)) : [], [images, targets, experiment]);
  const all = (key: "group_id" | "unit_id", id: string) => targets.every(image => fields?.[image]?.[key] === id);
  // What the folders and the files say comes first. That every image is an animal is said last: for the fields of a dish it is wrong.
  const offered = ways.flatMap(way => {
    const names = namesOfParts(way), one = names.length < 2, from = FROM[way.by];
    return one && units.some(({label}) => label === names[0]) ? [] : [{key: `${way.by} ${names.join("/")}`, onChoose: () => onChange(divideBy(experiment, way, targets)),
      label: one ? `${names[0]}（${from}）` : `${from}ごとに分ける：${names.length > MOST ? `${names[0]}〜${names.at(-1)}` : names.join("、")}`}];
  });
  return <>
    <Menu label="群を変える" disabled={none} choices={groups.map(({id, label}) => ({key: id, label, chosen: all("group_id", id), onChoose: () => onChange(moveTo(experiment, targets, "groups", label))}))}
      onName={text => onChange(moveTo(experiment, targets, "groups", text))} named="新しい群"/>
    <Menu label={animal ? "個体を変える" : "実験回を変える"} disabled={none} choices={[...offered, ...(animal ? [] : units).map(({id, label}) => ({key: id, label, chosen: all("unit_id", id), onChoose: () => onChange(moveTo(experiment, targets, "units", label))})),
      {key: "apart", label: "1 枚が 1 匹・1 人", onChoose: () => onChange(apart(experiment, targets))}]}
      onName={text => onChange(together(experiment, targets, unit, text))} named={animal ? "同じ個体にする名前" : "新しい実験回"}/>
    {joining && <button type="button" className={styles.button} onClick={joining.onJoin}>1 つの視野にまとめる{joining.places > 1 ? `（${joining.places} か所）` : ""}</button>}
    <button type="button" className={styles.button} disabled={none} onClick={onLeave}>外す</button>
  </>;
}

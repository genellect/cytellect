"use client";
import {useEffect, useRef, useState} from "react";
import {download, errorMessage, fetchBlob} from "@/lib/api";
import type {Live} from "@/lib/flow/figure";
import {fileOf, packageOf, type KeptFigure} from "@/lib/flow/save-figure";
import {Menu} from "./Menu";
import styles from "./flow.module.css";

interface Props {
  live: Live; title: string;
  /** The figure does not know yet what was done last: what is saved is the one after it. */
  behind: boolean;
  /** Calculates the figure of the screen from results that never change, and draws it for a paper. */
  onKeep: (live: Live) => Promise<KeptFigure>;
}
/** A name that every computer takes for a file. */
const fileName = (title: string) => title.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 80) || "figure";

/** The figure as a file, or on the clipboard for a slide. */
export function SaveFigure({live, title, behind, onKeep}: Props) {
  const [busy, setBusy] = useState(false), [said, setSaid] = useState<{text: string; failed: boolean} | null>(null), kept = useRef<{live: Live; figure: Promise<KeptFigure>} | null>(null);
  const latest = useRef({live, onKeep, behind}), waiting = useRef<Array<() => void>>([]);
  useEffect(() => {latest.current = {live, onKeep, behind};if (!behind) for (const go of waiting.current.splice(0)) go();});
  /** One figure of what is on the screen, however often it is saved. */
  const keep = async () => {
    while (latest.current.behind) await new Promise<void>(resolve => {waiting.current.push(resolve);});
    const {live, onKeep} = latest.current;
    if (kept.current?.live !== live) {
      const own = {live, figure: onKeep(live)};
      own.figure.catch(() => {if (kept.current === own) kept.current = null;});
      kept.current = own;
    }
    return kept.current.figure;
  };
  const run = async (work: (figure: KeptFigure) => Promise<unknown>, done: string, before?: () => Promise<unknown>) => {
    setBusy(true);setSaid(null);
    try {await (before ? before() : keep().then(work));setSaid({text: done, failed: false});} catch (error) {setSaid({text: errorMessage(error), failed: true});} finally {setBusy(false);}
  };
  const drawn = (figure: KeptFigure, ending: string) => {const path = fileOf(figure, ending);if (!path) throw new Error("この形式の図がない。");return path;};
  const save = (ending: string) => run(figure => download(drawn(figure, ending), `${fileName(title)}${ending}`), "保存した");
  // The clipboard is given the picture as it arrives, so that the press still counts as the researcher's.
  const copy = () => run(async () => {}, "コピーした", () => navigator.clipboard.write([new ClipboardItem({"image/png": keep().then(figure => fetchBlob(drawn(figure, ".png"))).then(blob => new Blob([blob], {type: "image/png"}))})]));
  return <span className={styles.save}>
    {busy ? <span role="status">図を作成中</span> : said && <span role={said.failed ? "alert" : "status"}>{said.text}</span>}
    <Menu label="図を保存" end disabled={busy} choices={[
      {key: "pdf", label: "PDF（論文用）", onChoose: () => void save(".pdf")}, {key: "svg", label: "SVG（あとで編集できる）", onChoose: () => void save(".svg")}, {key: "png", label: "PNG（スライド用）", onChoose: () => void save(".png")},
      {key: "copy", label: "図をコピー", onChoose: () => void copy()},
      {key: "all", label: "図、説明、方法、値をまとめて（ZIP）", onChoose: () => void run(async figure => download(await packageOf(figure), `${fileName(title)}.zip`), "保存した")}]}/>
  </span>;
}

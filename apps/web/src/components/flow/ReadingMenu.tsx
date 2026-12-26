"use client";
import {planeChoice, readingOptions, timeChoice, type ReadingChoice} from "@/lib/flow/image-reading";
import type {ReviewField} from "@/lib/workspace/review-preview";
import {Menu} from "./Menu";
import styles from "./flow.module.css";

/** How the open image was read from its file, and how it can be read instead: all images of its form follow. */
export function ReadingMenu({read, busy, onRead}: {read: NonNullable<ReviewField["read"]>; busy: boolean; onRead: (choice: ReadingChoice) => void}) {
  const {options, plane, time} = readingOptions(read.how), counted = plane ?? time;
  if (!read.lines.length) return null;
  return <div className={styles.read}>
    <ul>{read.lines.map(line => <li key={line}>{line}</li>)}</ul>
    {(options.length > 0 || counted !== null) && <Menu label="読み方を変える" disabled={busy} choices={options.map(({key, label, chosen, choice}) => ({key, label, chosen, onChoose: () => onRead(choice)}))}
      named={plane ? `使う 1 枚の番号（1〜${plane}）` : time ? `使う時刻の番号（1〜${time}）` : undefined}
      onName={counted === null ? undefined : text => {const number = Number(text.normalize("NFKC"));if (Number.isInteger(number) && number >= 1 && number <= counted) onRead(plane ? planeChoice(read.how, number) : timeChoice(read.how, number));}}/>}
  </div>;
}

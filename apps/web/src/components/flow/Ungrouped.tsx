"use client";
import {useMemo, type ReactNode} from "react";
import {Images, type NamedImage} from "@/lib/flow/table-key";
import type {PastedTable} from "@/lib/flow/use-table";
import {plateOf} from "@/lib/flow/wells";
import {PasteHere} from "./PastedTable";
import {Plate, heightOf} from "./Plate";
import styles from "./pasted-table.module.css";

interface Help {
  /** Stands above all images as long as one of them has no group: wells are marked one group after the other, and the picture must not
   * move while the images go to their places. `height`: what it takes of the panel. */
  above: ReactNode; height: number;
  /** Stands with the images that have no group. */
  beside: ReactNode;
}
/** What helps where images have no group: the researcher's own table, and, where the names hold wells, the picture of the plate. `open`:
 * there are such images, and all are here. */
export function useUngrouped({images, open, pasted, groupOf, selected, onSelect}: {images: readonly NamedImage[]; open: boolean; pasted: PastedTable; groupOf: (image: string) => string; selected: ReadonlySet<string>; onSelect: (selected: ReadonlySet<string>) => void}): Help {
  const plate = useMemo(() => open ? plateOf(new Images(images).wells, images.map(({id}) => id)) : null, [images, open]), paste = <PasteHere onPaste={pasted.paste}/>;
  if (!open) return {above: null, height: 0, beside: null};
  return plate ? {above: <div className={styles.ungrouped}><Plate plate={plate} groupOf={groupOf} selected={selected} onSelect={onSelect}/>{paste}</div>, height: heightOf(plate), beside: null} : {above: null, height: 0, beside: paste};
}

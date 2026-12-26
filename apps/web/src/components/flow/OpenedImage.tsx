"use client";
import {useEffect, useRef, useState, useSyncExternalStore, type ReactNode} from "react";
import {ReviewImageCanvas} from "@/components/workspace/review/ReviewImageCanvas";
import {brightness, onScale} from "@/lib/flow/brightness";
import {pictures} from "@/lib/flow/pictures";
import type {MaskOperation, SavedResult} from "@/lib/workspace/api-adapter";
import type {ReviewField} from "@/lib/workspace/review-preview";
import type {PlaneRange} from "@/lib/shared-display";
import type {Point} from "@/lib/types";
import type {ShownStain} from "./Thumbnail";
import styles from "./flow.module.css";

interface Layer {src: string; color: string; range: PlaneRange | null; scale: string}
/** The full pictures of an image as addresses, for the stains shown. */
function useAddresses(field: string, stains: readonly ShownStain[]): Layer[] | null {
  const [shown, setShown] = useState<{key: string; layers: Layer[]} | null>(null), key = `${field}\n${stains.map(({id, color}) => `${id} ${color}`).join("\n")}`;
  useEffect(() => {
    let current = true;
    const [id, ...lines] = key.split("\n"), own = lines.filter(Boolean).map(line => line.split(" ")), asked = own.map(([channel]) => pictures.get(id, channel, "full")), made: string[] = [];
    void Promise.all(asked.map(({loaded}) => loaded)).then(all => {
      if (!current) return;
      setShown({key, layers: all.map(({blob, range, type}, index) => {const src = URL.createObjectURL(blob);made.push(src);return {src, color: own[index][1], range, scale: `${own[index][0]} ${type}`};})});
    }, () => {});
    return () => {current = false;for (const {release} of asked) release();for (const src of made) URL.revokeObjectURL(src);};
  }, [key]);
  return shown?.key === key ? shown.layers : null;
}

interface Props {
  field: ReviewField; result: SavedResult | undefined;
  stains: readonly ShownStain[];
  /** Where it stands in the experiment: 「ActD ・ Rep2」. */
  place: string;
  /** The nuclei that are positive, where the figure counts these. */
  positive: ReadonlySet<number> | null;
  /** The nucleus chosen here or in the figure. */
  region: number | null; onRegion: (region: number | null) => void;
  /** Its outlines can be corrected now. */
  editable: boolean;
  onEdit: (operation: MaskOperation, polygon: Point[], region?: number, merged?: number[]) => Promise<void>;
  onDelete: (region: number) => Promise<void>;
  /** The image before (-1) or after (1) it, ``at`` of ``of`` images. */
  at: number; of: number; onStep: (step: -1 | 1) => void; onClose: () => void;
  children: ReactNode;
}

/** The image that is open: its outlines are corrected here, and the figure follows. */
export function OpenedImage({field, result, stains, place, positive, region, onRegion, editable, onEdit, onDelete, at, of, onStep, onClose, children}: Props) {
  // As bright as in the row of all images, or as this one alone is seen best: to look at outlines, not to compare.
  const [alone, setAlone] = useState(false), pictures = useAddresses(field.id, stains);
  const scales = useSyncExternalStore(brightness.subscribe, () => pictures?.map(({scale}) => {const range = (alone ? brightness.levels(scale, field.id) : null) ?? brightness.range(scale);return range ? `${range.black} ${range.white}` : "";}).join("\n") ?? "", () => "");
  const layers = pictures?.map(({src, color, range}, index) => {const [black, white] = (scales.split("\n")[index] || "0 0").split(" ").map(Number);return {src, color, ...range && white > black ? onScale(range, {black, white}) : {}};});
  const revision = result?.revision ?? "";
  // A nucleus that is deleted is gone from the picture at once; the answer of the service follows.
  const [gone, setGone] = useState<{revision: string; regions: readonly number[]}>({revision, regions: []}), hidden = gone.revision === revision ? gone.regions : [];
  // With the answer it is over: when these outlines are taken back later, nothing of them is hidden.
  if (gone.revision !== revision) setGone({revision, regions: []});
  const contours = result?.masks.regions.filter(({id}) => !hidden.includes(id)) ?? [], ids = new Set(contours.map(({id}) => id)), count = result ? ids.size : null;
  const judged = positive && count ? [...ids].filter(id => positive.has(id)).length : null;
  const remove = async (own: number) => {
    setGone({revision, regions: [...hidden, own]});
    try {await onDelete(own);} catch (error) {setGone({revision, regions: []});throw error;}
  };
  // Where the page scrolls as a whole it opens below the images and out of sight: it comes into view.
  const section = useRef<HTMLElement>(null);
  useEffect(() => {
    const {top, bottom} = section.current!.getBoundingClientRect();
    if (top < 0 || bottom > window.innerHeight) section.current!.scrollIntoView({block: "start"});
  }, [field.id]);
  return <section className={styles.opened} aria-label="開いた画像" ref={section} onKeyDown={event => {if (event.key === "Escape" && !event.defaultPrevented) {event.preventDefault();onClose();}}}>
    <div className={styles.canvas}>
      {layers?.length ? <ReviewImageCanvas src={layers[0].src} layers={layers} width={field.width} height={field.height} contours={contours} selected={region ?? undefined} onSelect={onRegion} onDeselect={() => onRegion(null)}
        oneStop numbered={false} label={field.label} editingKey={`${field.id} ${result?.revision ?? ""}`} editDisabled={!editable} onEdit={editable ? onEdit : undefined} onDelete={editable ? remove : undefined}
        outlineTone="nuclear" classification={positive ? Object.fromEntries([...ids].map(id => [id, positive.has(id) ? "positive" : "negative"])) : undefined}/> : <p role="status">画像を読み込み中</p>}
    </div>
    <div className={styles.about}>
      <div className={styles.step}><button type="button" className={styles.button} disabled={at <= 1} aria-label="前の画像" title="前の画像" onClick={() => onStep(-1)}><i data-to="left" aria-hidden="true"/></button><span>{at} / {of}</span>
        <button type="button" className={styles.button} disabled={at >= of} aria-label="次の画像" title="次の画像" onClick={() => onStep(1)}><i data-to="right" aria-hidden="true"/></button>
        <button type="button" className={styles.button} onClick={onClose}>閉じる</button></div>
      <h2 title={field.label}>{field.label}</h2>
      <p>{[place, count === null ? "輪郭はまだない" : `核 ${count.toLocaleString("en-US")} 個${judged === null ? "" : `（陽性 ${judged.toLocaleString("en-US")} 個）`}`].filter(Boolean).join(" ・ ")}</p>
      {children}
      <label className={styles.alone} title="見え方だけが変わる。測る値は変わらない"><input type="checkbox" checked={alone} onChange={event => setAlone(event.target.checked)}/>この画像だけを見やすい明るさにする</label>
    </div>
  </section>;
}

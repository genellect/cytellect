"use client";
import {memo, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore} from "react";
import {brightness, levelsOf, onScale} from "@/lib/flow/brightness";
import {drawImage, lineOf, mixture, pictures, pictureStep, stepsOf, type PictureLayer} from "@/lib/flow/pictures";
import type {PlaneRange} from "@/lib/shared-display";
import type {Point} from "@/lib/types";
import styles from "./images-panel.module.css";

/** ``ids``: what its channel is called in every image that has it. */
export interface ShownStain {id: string; color: string; ids: Readonly<Record<string, string>>}
/** The stains that an image has, a line for each: the stain, its channel there, its colour. */
export const linesIn = (stains: readonly ShownStain[], field: string) => stains.flatMap(({id, color, ids}) => ids[field] ? [`${id} ${ids[field]} ${color}`] : []).join("\n");
export interface ThumbnailProps {
  field: string; width: number; height: number;
  /** The stains shown over each other, each in its colour. */
  stains: readonly ShownStain[];
  contours?: ReadonlyArray<{id: number; points: readonly Point[]}>;
  /** The nuclei that are positive, where the figure counts these. */
  positive?: ReadonlySet<number> | null;
  /** As bright as this image alone is seen best: where one looks at what it shows and compares nothing. */
  alone?: boolean;
  /** The size on the screen. */
  size: number;
  /** ``wait``: its nuclei are not found yet. ``failed``: they could not be. */
  state?: "wait" | "failed" | null;
  /** It comes near the part of the page that is seen, or leaves it. The same function every time. */
  onNear?: (field: string, near: boolean) => void;
}

interface Stained extends Omit<PictureLayer, "slope" | "offset"> {range: PlaneRange | null; scale: string}
/** One image of many: its stains and the outlines of its nuclei, drawn when it comes into view. A stain is shown on one scale of
 * brightness in all images, but for one that stands ``alone``. */
export const Thumbnail = memo(function Thumbnail({field, width, height, stains, contours, positive = null, alone = false, size, state = null, onNear}: ThumbnailProps) {
  const canvas = useRef<HTMLCanvasElement>(null), [near, setNear] = useState(false), [shown, setShown] = useState<readonly Stained[] | null>(null), [lost, setLost] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setNear(entry.isIntersecting), {rootMargin: "300px"});
    observer.observe(canvas.current!);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!near || !onNear) return;
    onNear(field, true);
    return () => onNear(field, false);
  }, [near, field, onNear]);
  const key = linesIn(stains, field);
  useEffect(() => {
    if (!near) return;
    let current = true;
    const layers = key.split("\n").filter(Boolean).map(line => line.split(" ")), asked = layers.map(([, channel]) => pictures.get(field, channel, "small"));
    Promise.all(asked.map(async ({loaded}, index) => {
      const {blob, range, type} = await loaded, {histogram, ...own} = await stepsOf(blob), scale = `${layers[index][0]} ${type}`;
      if (range) brightness.note(scale, field, levelsOf(range, histogram));
      return {...own, color: layers[index][2], range, scale};
    })).then(own => {if (current) {setShown(own);setLost(false);}}, () => {if (current) setLost(true);});
    return () => {current = false;for (const {release} of asked) release();};
  }, [near, field, key]);
  const scales = useSyncExternalStore(brightness.subscribe, () => shown?.map(({scale}) => {const range = (alone ? brightness.levels(scale, field) : null) ?? brightness.range(scale);return range ? `${range.black} ${range.white}` : "";}).join("\n") ?? "", () => "");
  const picture = useMemo(() => shown && mixture(shown.map((layer, index) => {
    const [black, white] = (scales.split("\n")[index] || "0 1").split(" ").map(Number);
    return {...layer, ...layer.range ? onScale(layer.range, {black, white}) : {slope: 1, offset: 0}};
  })), [shown, scales]);
  // Twice the pixels of the screen at most: sharp outlines without large canvases.
  const density = Math.min(2, typeof devicePixelRatio === "number" ? Math.max(1, devicePixelRatio) : 1), scale = size * density / Math.max(width, 1);
  // Before the browser shows it: a canvas of another size is empty until it is drawn.
  useLayoutEffect(() => {
    if (near && picture && canvas.current) drawImage(canvas.current, {picture, step: pictureStep(width, height, "small"), scale, contours, positive, line: density * lineOf(contours ?? [], size / Math.max(width, 1))});
  }, [near, picture, contours, positive, scale, density, size, width, height]);
  return <span className={styles.picture} data-state={lost ? "failed" : shown ? state ?? undefined : "wait"} style={{width: size, height: Math.round(size * height / Math.max(width, 1))}}>
    <canvas ref={canvas} width={Math.round(size * density)} height={Math.max(1, Math.round(height * scale))} aria-hidden="true"/>
  </span>;
});

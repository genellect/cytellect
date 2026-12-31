"use client";

import type {AtLimitMark} from "@/lib/workspace/saturation";
import {Fragment, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent, type PointerEvent} from "react";
import type {Point} from "@/lib/types";
import type {MaskOperation} from "@/lib/workspace/api-adapter";
import {compoundOutlines} from "../../../lib/workspace/compound-outlines";
import {drawnIds, isStep, outlinesOf, sameOutlinesOn, type Drawing, type SentDrawing} from "../../../lib/workspace/corrections";
import {contextLabel, enclosedRegions, enclosingOutline, outerRings, pickEnclosedRegion, type ContextNames} from "../../../lib/workspace/context-pick";
import {placeValueLabels, regionAnnotations, regionBoxes, valueLabelCap, valueLabelSize, VALUE_FONT_PX, type ScreenRect} from "../../../lib/workspace/image-viewport";
import styles from "./review-image.module.css";
import {isShowcaseNoticeError} from "./showcase-ui";


export interface ReviewImageCanvasProps {
  src: string;
  width: number;
  height: number;
  contours: Array<{id: number; points: Point[]}>;
  selected?: number;
  /** Each region's saved decision (channel gate or GFP gate), drawn apart by state (MV-03). */
  classification?: Record<number, RegionClassification>;
  /** The image's colour mode (MV-01); "compartments" fills the nuclei and draws `fills` (their nucleoli) apart. */
  colorBy?: "outline" | "positivity" | "compartments";
  /** Display-only regions filled inside the selectable ones (the nucleoli of each nucleus). */
  fills?: Array<{id: number; points: Point[]}>;
  /** What the colours mean on this image, with counts where they are counts (MV-03). */
  legend?: Array<{key: string; label: string; count?: number}>;
  onSelect: (id: number) => void;
  label: string;
  /** The mark at the corner of an image with saturated regions, shown with their outlines (lib/workspace/saturation.ts). */
  atLimit?: AtLimitMark | null;
  showMasks?: boolean;
  onOpen?: () => void;
  className?: string;
  style?: CSSProperties;
  /** Canonical field/target/mask revision identity. Changes never retarget an unfinished edit. */
  editingKey?: string;
  /** The field and target alone. A drawing that `onSave` takes holds as long as these and the regions that it corrects are the same. */
  place?: string;
  loading?: boolean;
  editDisabled?: boolean;
  /** Takes a drawing or a deletion at once, and saves it in its turn: the image is free for the next one. Meanwhile it is in `drawings`,
   * and shown as it will be: what was drawn as an outline of its own kind, and what it takes away faded. A refused one comes back. */
  onSave?: (drawing: Drawing) => void; drawings?: readonly SentDrawing[]; onDrop?: (id: number) => void; onReload?: () => void;
  /** The image is not on the screen: what was refused waits, and holds nothing up. */
  away?: boolean;
  /** An undo or a redo is being saved: the regions that go or change, and the outlines that come. Meanwhile no value stands on the image. */
  changing?: {ids: readonly number[]; outlines: readonly Point[][]} | null;
  onEdit?: (operation: MaskOperation, polygon: Point[], region?: number, merged?: number[]) => Promise<void>;
  onDelete?: (region: number) => Promise<void>;
  onUndo?: () => Promise<void> | void;
  onRedo?: () => Promise<void> | void;
  canUndo?: boolean;
  canRedo?: boolean;
  onEditingChange?: (active: boolean) => void;
  viewport?: ReviewImageViewport | null;
  onViewportChange?: (value: ReviewImageViewport | null) => void;
  /** The empty width to the right of the image (CSS px): the controls stand there, off the image, where they fit (#347). */
  margin?: number;
  backgroundPolygon?: Point[];
  /** A correction that is saved and not measured yet (display only): the outline as it was drawn, and the regions it is of. */
  correction?: {ids: readonly number[]; polygon: readonly (readonly [number, number])[]};
  backgroundEdit?: {requestId:string;onSave:(polygon:Point[])=>Promise<void>;onCancel:()=>void};
  /** Display-only colour merge of grayscale channel previews (screen blend); `src` stays the measured channel. */
  layers?: Array<{src: string; color: string}>;
  /** Outline colour over colour layers: apart from the nuclear stain ("nuclear") or from the marker ("marker"). */
  outlineTone?: "nuclear" | "marker";
  /** Outlines of an enclosing structure (e.g. nuclei around nucleoli). They are never selected themselves. */
  context?: Array<{id: number; points: Point[]}>;
  /** When set, a click inside an enclosing outline picks it (a cell's nucleus) and selects the nearest region it
   *  encloses (its nucleolus), or no region when it encloses none. The picked outline, or the one that encloses the
   *  selected region, is marked and stated as 「核 12：核小体 3」. */
  contextNames?: ContextNames;
  /** Clears the selection: a picked enclosing outline that encloses no region leaves no region selected. */
  onDeselect?: (outline?: number) => void;
  /** Whether this image's field holds the selection (side by side, only one pane's field does): a cell is marked only there. */
  active?: boolean;
  /** The enclosing structure a per-structure value belongs to (a nucleus whose nucleoli were measured), outlined apart. */
  contextSelected?: number;
  /** The measure asked for (#317 B6, M24): each region's value as the table shows it. With `every` (the default), every
   *  value is written on the image just above its region's outline (below it when there is no room), never over the
   *  region, under the view's controls or across the image's edge; a value that would overlap another is omitted until
   *  the image is magnified. The selected region and the region under the pointer show their number with the value.
   *  Without `every` (the public demo, as recorded), only those two show it, at the region. Display only: the values
   *  come from the API, and nothing is coloured by them. `excluded` regions are written apart, as their outlines are. */
  values?: {label: string; text: (region: number) => string | undefined; excluded?: (region: number) => boolean; every?: boolean};
  /** Where each region's value is written: outlines of the regions the values belong to (the nuclei of the same run,
   *  candidates or adopted), when the outlines on screen are another structure or miss some (a nucleus without
   *  nucleoplasm). Display only: never drawn, never selected. The outlines on screen are used when absent. */
  anchors?: Array<{id: number; points: Point[]}>;
  /** Initial magnification relative to the whole-image fit (display only). */
  initialZoom?: number;
  /** Image point (source pixels) the initial magnification centres on; the image centre when absent. */
  initialFocus?: Point;
}

export type RegionClassification = "positive" | "negative" | "unclassified" | "control" | "excluded" | "unknown";

/** feColorMatrix that maps a grayscale preview onto one display colour (#rrggbb). */
function tint(color: string) {
  const [r, g, b] = [1, 3, 5].map(index => parseInt(color.slice(index, index + 2), 16) / 255);
  return `${r} 0 0 0 0  ${g} 0 0 0 0  ${b} 0 0 0 0  0 0 0 1 0`;
}

type Camera = {scale: number; x: number; y: number};
type Size = {width: number; height: number};
export type ReviewImageViewport = {scale: number; centerX: number; centerY: number};
const HELD = "この領域は保存中です。";
type EditDraft = {/** Of the refused drawing that it was. */ sent?: number; on?: Drawing["on"]; identity: string; operation: MaskOperation | "background"; polygon: Point[]; region?: number; merged: number[]};

/** Screen geometry only. Source pixels and saved contour coordinates are never altered. */
export function reviewImageFit(image: Size, viewport: Size): Camera {
  if (Math.min(image.width, image.height, viewport.width, viewport.height) <= 0) return {scale: 1, x: 0, y: 0};
  const scale = Math.min(viewport.width / image.width, viewport.height / image.height);
  return {scale, x: (viewport.width - image.width * scale) / 2, y: (viewport.height - image.height * scale) / 2};
}

/** Toolbar zoom text; null until both the image and its viewport have a size (no fit exists yet). */
export function reviewImageZoomLabel(camera: Camera, image: Size, viewport: Size): string | null {
  return Math.min(image.width, image.height, viewport.width, viewport.height) > 0 ? `${Math.round(camera.scale * 100)}%` : null;
}

export function reviewImageZoom(camera: Camera, scale: number, anchor: {x: number; y: number}): Camera {
  const factor = scale / camera.scale;
  return {scale, x: anchor.x - (anchor.x - camera.x) * factor, y: anchor.y - (anchor.y - camera.y) * factor};
}

function boundedCamera(camera: Camera, image: Size, viewport: Size): Camera {
  const bound = (position: number, length: number, available: number) => length <= available ? (available - length) / 2 : Math.max(available - length, Math.min(0, position));
  return {...camera, x: bound(camera.x, image.width * camera.scale, viewport.width), y: bound(camera.y, image.height * camera.scale, viewport.height)};
}

export function reviewImagePoint(camera: Camera, point: {x: number; y: number}): Point {
  return [(point.x - camera.x) / camera.scale, (point.y - camera.y) / camera.scale];
}

export function reviewViewportCamera(viewport: ReviewImageViewport, available: Size): Camera {
  return {scale: viewport.scale, x: available.width / 2 - viewport.centerX * viewport.scale, y: available.height / 2 - viewport.centerY * viewport.scale};
}

/** Reveal a selected source object without changing magnification or moving visible objects. */
export function reviewImageReveal(camera: Camera, anchor: {x:number;y:number}, image: Size, available: Size): Camera {
  const x=anchor.x*camera.scale+camera.x,y=anchor.y*camera.scale+camera.y;
  if(x>=0&&x<=available.width&&y>=0&&y<=available.height)return camera;
  return boundedCamera({...camera,x:available.width/2-anchor.x*camera.scale,y:available.height/2-anchor.y*camera.scale},image,available);
}

/**
 * Whether the canvas takes input (selection and the editing tools). A new image waits for its own load. A redraw of the
 * image on screen, the same field, mask revision and size (`frame`) under another URL (the shared display range of the
 * two panes replacing each image's own, a re-created preview), keeps the canvas usable while the new URL loads: the
 * regions are the same, and a click at that moment is acted on instead of meeting a tool disabled for that instant.
 * Without an editing identity (`frame` null), every new URL waits for its load.
 */
export function reviewImageReady(src: string, frame: string | null, loaded: {source: string | null; frame: string | null}, layers: ReadonlySet<string>): boolean {
  return loaded.source === src || layers.has(src) || (frame !== null && loaded.frame === frame);
}
export function reviewImageSelection(ids: readonly number[], selected: number | undefined, direction: -1 | 1): number | undefined {
  const unique = [...new Set(ids)].sort((a, b) => a - b);
  if (!unique.length) return undefined;
  const index = selected === undefined ? -1 : unique.indexOf(selected);
  return unique[index === -1 ? (direction === 1 ? 0 : unique.length - 1) : (index + direction + unique.length) % unique.length];
}

const iconPaths = {fit: "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5", layers: "m3 8 9-5 9 5-9 5-9-5Zm0 5 9 5 9-5M3 18l9 5 9-5", open: "M14 3h7v7M21 3l-9 9M10 5H4v15h15v-6", add: "M3 15 14 4l6 6L9 21H3v-6Zm9-9 6 6M17 2v5M14.5 4.5h5", replace: "m4 16 11-11 4 4L8 20H4v-4Zm9-9 4 4M16 4l2-2 4 4-2 2", split: "M9 9 20 20M9 15 20 4M4 4a3 3 0 1 0 4 4 3 3 0 0 0-4-4Zm0 12a3 3 0 1 0 4 4 3 3 0 0 0-4-4Z", merge: "M3 3h6v6H3zM15 15h6v6h-6zM9 6h7v5M16 11l-3-3m3 3 3-3M6 9v7h5M11 16l-3-3m3 3-3 3", delete: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7", undo: "M9 5 4 10l5 5M4 10h10a6 6 0 0 1 0 12", redo: "m15 5 5 5-5 5M20 10H10a6 6 0 0 0 0 12", save: "m4 12 5 5L20 6", cancel: "m6 6 12 12M6 18 18 6"};
function Icon({kind}: {kind: keyof typeof iconPaths}) {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={iconPaths[kind]}/></svg>;
}

/** The width a column of controls takes beside an image, with its gap (CSS px). */
const CONTROL_COLUMN = 44;
/** The heights a column needs: the view's controls, every outline tool of a chosen region, and both in one. A lower image
 * keeps them on it, so they never lie over the table under it. */
const VIEW_COLUMN = 206, TOOL_COLUMN = 236, BOTH_IN_ONE = 440;

/** A peak whose top is cut off. */
export const AtLimitIcon = () => <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M1 10.5 4 3h4l3 7.5"/></svg>;

export function ReviewImageCanvas({src, width, height, contours, selected, classification, colorBy, fills, legend, onSelect, label, atLimit, showMasks = true, onOpen, className, style, editingKey, place, loading = false, outlineTone, editDisabled = false, onSave, drawings, onDrop, onReload, away = false, changing, onEdit, onDelete, onUndo, onRedo, canUndo = false, canRedo = false, onEditingChange, viewport: sharedViewport, onViewportChange, backgroundPolygon, backgroundEdit, correction, layers, context, contextSelected, contextNames, onDeselect, active = true, initialZoom, initialFocus, values, anchors, margin = 0}: ReviewImageCanvasProps) {
  const viewportRef = useRef<HTMLDivElement>(null), frameRef = useRef<HTMLDivElement>(null);
  // 領域を描画, and whether a drawing that ended has still to give the focus back to it.
  const drawButton = useRef<HTMLButtonElement>(null), drew = useRef(false);
  const [available, setAvailable] = useState<Size>({width: 0, height: 0});
  const [manual, setManual] = useState<{source: string; camera: Camera} | null>(null);
  const [masksEnabled, setMasksEnabled] = useState(true);
  const [failedSource, setFailedSource] = useState<string | null>(null);
  // The last image loaded, and the field, revision and size it showed (reviewImageReady).
  const [loaded, setLoaded] = useState<{source: string | null; frame: string | null}>({source: null, frame: null});
  // Colour layers stay mounted when the measured channel changes, so each layer's load is remembered.
  const [loadedLayers, setLoadedLayers] = useState<ReadonlySet<string>>(new Set());
  const frame = editingKey === undefined ? null : `${editingKey}:${width}:${height}`;
  const ready = reviewImageReady(src, frame, loaded, loadedLayers);
  const [dragging, setDragging] = useState(false);
  const [draft, setDraft] = useState<EditDraft | null>(null);
  const [saving, setSaving] = useState(false);
  const [said, setError] = useState("");
  // The enclosing outline the visitor clicked, and the region that click selected (none when it encloses none). It
  // stands while that selection does; another selection forgets it.
  const [picked, setPicked] = useState<{identity: string; id: number; region: number | undefined} | null>(null);
  useEffect(() => {if (picked && (!active || selected !== picked.region)) setPicked(null);}, [picked, selected, active]);
  // Another enclosing outline chosen outside the image (a row of the table) takes over from the picked one.
  const lastContext = useRef(contextSelected);
  useEffect(() => {
    if (lastContext.current === contextSelected) return;
    lastContext.current = contextSelected;
    if (contextSelected !== undefined) setPicked(current => current && current.id !== contextSelected ? null : current);
  }, [contextSelected]);
  const pending = useRef(false);
  const focusedSelection = useRef("");
  const drawingPointer = useRef<number | null>(null);
  // A drawing that comes back takes no point at once: a press of that moment was meant for something else.
  const opens = useRef(0);
  const drag = useRef<{pointer: number; x: number; y: number; camera: Camera; moved: boolean} | null>(null);
  const suppressClick = useRef(false);
  const source = `${src}:${width}:${height}`;
  const identity = `${editingKey ?? ""}:${source}`, drawnOn = (operation: EditDraft["operation"]) => place && operation !== "background" ? place : identity;
  const imageSize = {width, height};
  const whole = reviewImageFit(imageSize, available);
  // 画像全体を表示 switches to the whole-image fit, which keeps following viewport size changes.
  const [wholeView, setWholeView] = useState(false);
  const factor = initialZoom;
  const zoomed = factor && factor > 1 && !wholeView ? whole.scale * factor : 0;
  const fit = zoomed ? boundedCamera(initialFocus
    ? {scale: zoomed, x: available.width / 2 - initialFocus[0] * zoomed, y: available.height / 2 - initialFocus[1] * zoomed}
    : reviewImageZoom(whole, zoomed, {x: available.width / 2, y: available.height / 2}), imageSize, available) : whole;
  const camera = sharedViewport !== undefined ? sharedViewport === null ? fit : boundedCamera(reviewViewportCamera(sharedViewport, available), imageSize, available) : manual?.source === source ? boundedCamera(manual.camera, imageSize, available) : fit;
  const zoomLabel = reviewImageZoomLabel(camera, imageSize, available), measured = zoomLabel !== null;
  const visible = showMasks && (masksEnabled || !!draft);
  const interactionBlocked = loading || !ready || failedSource === src || saving;
  const blocked = interactionBlocked || (editDisabled && draft?.operation !== "background");
  // While a save is in flight the adopted revision changes before the draft closes; that is not a stale edit.
  const stale = !!draft && !saving && (draft.identity !== drawnOn(draft.operation) || !!draft.on && !sameOutlinesOn(draft.on, contours));
  // What was refused is drawn on where the image takes corrections now. Of a deletion only the reason is said.
  const refusals = onSave ? drawings?.filter(one => one.state === "refused") ?? [] : [], refused = refusals.find((one): one is SentDrawing & {operation: MaskOperation} => one.operation !== "delete" && !isStep(one.operation)), undeleted = refusals.find(one => one.operation === "delete");
  const underWay = drawings?.filter(one => one.state !== "refused") ?? [], step = !underWay.some(one => one.state === "saving" && !isStep(one.operation)) ? changing : null;
  const coming = [...underWay.flatMap(one => one.polygon.length ? [one.polygon] : []), ...step?.outlines ?? []];
  /** The outlines that the corrections being saved take away or change. */
  const leaving = [...underWay.flatMap(one => one.operation === "split" ? [] : one.ids), ...step?.ids ?? []];
  // A region whose own correction is not saved yet is left alone until then: what is drawn for it now would not fit it afterwards.
  const held = new Set([...underWay.flatMap(one => one.ids), ...leaving]), locked = selected !== undefined && held.has(selected), quiet = underWay.length > 0 || !!changing;
  const selectedExists = selected !== undefined && contours.some(contour => contour.id === selected);
  const canSave = !!draft && !stale && !blocked && (draft.operation === "merge" ? draft.merged.length >= 2 : new Set(draft.polygon.map(point => point.join(","))).size >= 3);
  useEffect(() => {setError(current => current === HELD ? "" : current);}, [selected]);
  const error = said === HELD && !held.size ? "" : said;
  const whyNot = [undeleted, refused].flatMap(one => one?.reason ? [[one === undeleted ? "削除できませんでした。" : draft && draft.sent !== one.id ? "前の描画を保存できませんでした。" : "保存できませんでした。", one.reason]] : []);
  const outlines = useMemo(() => contours.map(contour => ({outline: {id: String(contour.id), points: contour.points}, state: "included" as const})), [contours]);
  const regions = useMemo(() => compoundOutlines(outlines), [outlines]);
  const selectedAnchor = useMemo(() => selected === undefined ? undefined : regionAnnotations(outlines.filter(value => Number(value.outline.id) === selected))[0], [outlines, selected]);
  // The region under the pointer, whose requested value is written beside it as the selected region's is.
  const [hovered, setHovered] = useState<number>();
  const hoveredAnchor = useMemo(() => hovered === undefined || hovered === selected || !values ? undefined : regionAnnotations(outlines.filter(value => Number(value.outline.id) === hovered))[0], [outlines, hovered, selected, values]);
  // Values of enclosing structures (each nucleus's nucleoli, while the image shows nucleoli) are read, written and named
  // by the nucleus around the region, whose number is not the region's own.
  const owners = useMemo(() => values && anchors && contextNames ? new Map(outerRings(contours).map(ring => [ring.id, enclosingOutline(ring, anchors)])) : undefined, [values, anchors, contextNames, contours]);
  const ownerOf = (id: number | undefined) => id === undefined || !owners ? id : owners.get(id);
  const valueOf = (id: number | undefined) => {const owner = ownerOf(id); return owner === undefined || quiet ? undefined : values?.text(owner);};
  // Every value of the requested measure, beside its region (#317 B6, M24). Placed in the view as shown, clear of the
  // regions, of the view's controls and of each other; the selected and the pointed region show theirs with their number.
  const [valuesEnabled, setValuesEnabled] = useState(true);
  const everyValue = !!values && values.every !== false;
  const valueItems = useMemo(() => {
    if (!everyValue || !values) return [];
    return [...regionBoxes(anchors ?? contours)].flatMap(([id, box]) => {const text = values.text(id); return text !== undefined && text !== "—" ? [{id, text, excluded: !!values.excluded?.(id), box}] : [];});
  }, [everyValue, values, anchors, contours]);
  const valueBoxes = useMemo(() => everyValue ? regionBoxes(anchors ?? contours) : new Map<number, {left: number; top: number; right: number; bottom: number}>(), [everyValue, anchors, contours]);
  // The view's own controls, which no value lies under: the two toolbars and the legend, measured where they are drawn.
  const toolbarRef = useRef<HTMLDivElement>(null), editToolbarRef = useRef<HTMLDivElement>(null), legendRef = useRef<HTMLUListElement>(null);
  const [avoid, setAvoid] = useState<ScreenRect[]>([]);
  const legendCount = legend?.length ?? 0, drafting = !!draft, editable = !!(onEdit || onDelete || onUndo || onRedo || backgroundEdit);
  useEffect(() => {
    const view = viewportRef.current;
    if (!view || !everyValue) return;
    const measure = () => {
      const origin = view.getBoundingClientRect();
      const next = [toolbarRef.current, editToolbarRef.current, legendRef.current].flatMap(node => {
        if (!node) return [];
        const rect = node.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0 ? [{left: rect.left - origin.left - 2, top: rect.top - origin.top - 2, right: rect.right - origin.left + 2, bottom: rect.bottom - origin.top + 2}] : [];
      });
      setAvoid(previous => JSON.stringify(previous) === JSON.stringify(next) ? previous : next);
    };
    measure();
    const observer = new ResizeObserver(measure);
    for (const node of [view, toolbarRef.current, editToolbarRef.current, legendRef.current]) if (node) observer.observe(node);
    return () => observer.disconnect();
  // The controls change size on their own (observed); they appear or go with the legend, editing and the values.
  }, [everyValue, legendCount, showMasks, masksEnabled, drafting, editable]);
  const shownWidth = Math.min(available.width, width * camera.scale), shownHeight = Math.min(available.height, height * camera.scale);
  const valueCap = valueLabelCap(shownWidth, shownHeight);
  const valuePlacement = useMemo(() => placeValueLabels(valueItems, {scale: camera.scale, x: camera.x, y: camera.y}, available, avoid, valueCap),
    [valueItems, camera.scale, camera.x, camera.y, available, avoid, valueCap]);
  const valuesShown = everyValue && valuesEnabled && showMasks && !draft && !quiet && valueItems.length > 0;
  const omitted = valuesShown ? valuePlacement.shown - valuePlacement.placed.length : 0;
  /** Where the selected or the pointed region's 「番号 · 値」 is written: above its outline when every value is shown (so
   *  it does not cover the region), else at the region as before. Source pixels. */
  const besideRegion = (id: number | undefined, anchor: {x: number; y: number} | undefined, text: string) => {
    const box = id === undefined ? undefined : valueBoxes.get(id);
    if (!anchor || !box || !everyValue || !(camera.scale > 0)) return anchor;
    const size = valueLabelSize(text), scale = camera.scale;
    const cx = Math.min(Math.max(((box.left + box.right) / 2) * scale + camera.x, size.width / 2 + 2), available.width - size.width / 2 - 2);
    const above = box.top * scale + camera.y - 2 - size.height / 2, below = box.bottom * scale + camera.y + 2 + size.height / 2;
    // Above, else below, else (a region magnified past the view) at the region, kept inside the view.
    const inside = (y: number) => y - size.height / 2 >= 2 && y + size.height / 2 <= available.height - 2;
    const cy = inside(above) ? above : inside(below) ? below
      : Math.min(Math.max(anchor.y * scale + camera.y, size.height / 2 + 2), available.height - size.height / 2 - 2);
    return {x: (cx - camera.x) / scale, y: (cy - camera.y) / scale};
  };
  // The cell the view states: the outline the visitor clicked while its selection stands (also one that encloses
  // none, with nothing selected), else the enclosing outline of the selected region (a nucleolus chosen directly or
  // from the table). Only in the image of the field that holds the selection.
  const cell = useMemo(() => {
    if (!contextNames || !context || !visible || draft || !active) return undefined;
    const outer = outerRings(context);
    const region = selected === undefined ? undefined : outerRings(contours).find(ring => ring.id === selected);
    const id = picked?.identity === identity && picked.region === selected ? picked.id : region ? enclosingOutline(region, context) : contextSelected;
    const outline = id === undefined ? undefined : outer.find(value => value.id === id);
    return outline ? {id: outline.id, regions: enclosedRegions(outline, contours).length} : undefined;
  }, [contextNames, context, visible, draft, active, selected, contours, picked, identity, contextSelected]);
  const syncBackground = useEffectEvent(()=>{
    if(backgroundEdit){setDraft({identity,operation:"background",polygon:[],merged:[]});setError("");onEditingChange?.(true);}
    else if(draft?.operation==="background"){setDraft(null);onEditingChange?.(false);}
  });
  useEffect(()=>{syncBackground();},[backgroundEdit?.requestId]);

  // Measured before the first paint: an unmeasured viewport has no fit, and the toolbar
  // must never show a placeholder scale (it showed 100% until the effect ran).
  useLayoutEffect(() => {
    const element = viewportRef.current;
    if (!element) return;
    const resize = () => setAvailable({width: element.clientWidth, height: element.clientHeight});
    const observer = new ResizeObserver(resize);
    observer.observe(element); resize();
    return () => observer.disconnect();
  }, []);

  const publishCamera = (next: Camera | null) => {
    if (onViewportChange) onViewportChange(next ? {scale: next.scale, centerX: (available.width / 2 - next.x) / next.scale, centerY: (available.height / 2 - next.y) / next.scale} : null);
    if (sharedViewport === undefined) setManual(next ? {source, camera: next} : null);
  };

  const revealSelection=useEffectEvent(()=>{
    if(selected===undefined){focusedSelection.current="";return;}
    if(!selectedAnchor||!ready||available.width<=0||available.height<=0||draft)return;
    const key=`${identity}:${selected}`;
    if(focusedSelection.current===key)return;
    focusedSelection.current=key;
    const revealed=reviewImageReveal(camera,selectedAnchor,imageSize,available);
    if(revealed!==camera)publishCamera(revealed);
  });
  useEffect(()=>{revealSelection();},[selected,selectedAnchor?.x,selectedAnchor?.y,identity,ready,available.width,available.height]);

  const changeZoom = (factor: number, anchor = {x: available.width / 2, y: available.height / 2}) => {
    const scale = Math.max(whole.scale, Math.min(Math.max(8, whole.scale * 8), camera.scale * factor));
    publishCamera(boundedCamera(reviewImageZoom(camera, scale, anchor), imageSize, available));
  };
  const wheel = useEffectEvent((event: WheelEvent) => {
    event.preventDefault();
    const bounds = viewportRef.current!.getBoundingClientRect();
    changeZoom(Math.exp(-Math.max(-100, Math.min(100, event.deltaY)) * 0.003), {x: event.clientX - bounds.left, y: event.clientY - bounds.top});
  });
  useEffect(() => {
    const element = viewportRef.current;
    if (!element) return;
    const listener = (event: WheelEvent) => wheel(event);
    element.addEventListener("wheel", listener, {passive: false});
    return () => element.removeEventListener("wheel", listener);
  }, []);

  const cancelEdit = () => {if (pending.current) return; if (draft?.sent) onDrop?.(draft.sent); if(draft?.operation==="background")backgroundEdit?.onCancel();setDraft(null); setError(""); drawingPointer.current = null; onEditingChange?.(false);};
  const startEdit = (operation: MaskOperation) => {
    if (blocked || !onEdit || (operation !== "add" && !selectedExists)) return;
    if (operation !== "add" && locked) {setError(HELD); return;}
    const merged = operation === "merge" && selected !== undefined ? [selected] : [];
    if (undeleted) onDrop?.(undeleted.id);
    setDraft({identity: drawnOn(operation), operation, polygon: [], region: selected, merged, ...(place ? {on: outlinesOf(contours, drawnIds({operation, region: selected, merged}))} : {})});
    setError(""); onEditingChange?.(true);
  };
  // One that was refused is drawn on, when nothing else is.
  const comesBack = useEffectEvent(() => {
    if (away || draft || !refused) return;
    const {id, operation, polygon, region, merged, on} = refused;
    // Its keys work at once, unless the researcher is somewhere else by now.
    const active = document.activeElement;drew.current = !!active && active !== document.body && !frameRef.current?.contains(active);
    opens.current = performance.now() + 500; setDraft({sent: id, identity: drawnOn(operation), operation, polygon, region, merged, on});onEditingChange?.(true);
  });
  const refusedId = refused?.id, idle = !draft;
  useEffect(() => {comesBack();}, [refusedId, idle, away]);
  // The image can go away under a drawing, as when it is not in the analysis any more: the page waits for it no longer.
  const goesAway = useEffectEvent(() => {if (draft) onEditingChange?.(false);});
  useEffect(() => () => goesAway(), []);
  // The button that starts a drawing gives way to the drawing's own, so the image takes the focus: Escape, Enter and
  // Backspace work from the start (#347). When the drawing ends, its buttons are gone too: the focus goes back to 領域を描画 once that can be pressed (saving
  // measures the regions again first), unless the researcher has moved on to something else.
  useEffect(() => {
    if (draft) {
      if (draft.operation === "background" || drew.current) return;
      drew.current = true; viewportRef.current?.focus({preventScroll: true}); return;
    }
    if (!drew.current) return;
    const active = document.activeElement, button = drawButton.current;
    if (active && active !== document.body && active !== viewportRef.current) {drew.current = false; return;}
    if (!button || button.disabled) return;
    drew.current = false; button.focus({preventScroll: true});
  });
  const commitEdit = async () => {
    if (!canSave || !draft || (draft.operation==="background"?!backgroundEdit:!onEdit) || pending.current) return;
    if (onSave && draft.operation !== "background") {
      const {operation, polygon, region, merged, on = {}, sent} = draft;
      if (sent) onDrop?.(sent);
      onSave({operation, polygon, region, merged, on}); setDraft(null); setError(""); onEditingChange?.(false); return;
    }
    pending.current = true; setSaving(true); setError("");
    try {
      const polygon=draft.polygon.map(point=>[...point] as Point);
      if(draft.operation==="background")await backgroundEdit!.onSave(polygon);
      else await onEdit!(draft.operation,polygon,draft.region,[...draft.merged]);
      setDraft(null); onEditingChange?.(false);
    }
    catch (cause) {
      // A demo limitation is announced by the workspace; the drawing is closed instead of failing.
      if (isShowcaseNoticeError(cause)) {if (draft.operation === "background") backgroundEdit?.onCancel(); setDraft(null); onEditingChange?.(false);}
      else setError("保存できませんでした。描画は保持しています。");
    }
    finally {pending.current = false; setSaving(false);}
  };
  const runAction = async (action: (() => Promise<void> | void) | undefined) => {
    if (!action || blocked || draft || pending.current) return;
    // Why it was refused is said by the page, with what helps.
    if (onSave) {await Promise.resolve(action()).catch(() => undefined); return;}
    pending.current = true; setSaving(true); setError("");
    try {await action();} catch (cause) {if (!isShowcaseNoticeError(cause)) setError("操作を完了できませんでした。");}
    finally {pending.current = false; setSaving(false);}
  };
  const deleteSelected = () => {
    if (selected === undefined || !onDelete || blocked) return;
    if (!onSave) {void runAction(() => onDelete(selected)); return;}
    if (undeleted) onDrop?.(undeleted.id);
    if (locked) setError(HELD);
    else onSave({operation: "delete", polygon: [], region: selected, merged: [], on: outlinesOf(contours, [selected])});
  };
  const chooseRegion = (id: number) => {
    if (suppressClick.current || interactionBlocked || stale) return;
    if (draft?.operation === "merge" && held.has(id)) setError(HELD);
    else if (draft?.operation === "merge") setDraft({...draft, merged: draft.merged.includes(id) ? draft.merged.filter(value => value !== id) : [...draft.merged, id], ...(draft.on ? {on: {...draft.on, ...outlinesOf(contours, [id])}} : {})});
    else if (!draft) onSelect(id);
  };
  // A nucleolus covers little of its nucleus, so a click on the nucleus reaches the nucleolus nearest to it.
  const chooseContext = (event: MouseEvent<SVGPolygonElement>, outline: number) => {
    event.stopPropagation();
    if (suppressClick.current || interactionBlocked || draft || !context) return;
    const bounds = viewportRef.current!.getBoundingClientRect();
    const choice = pickEnclosedRegion(reviewImagePoint(camera, {x: event.clientX - bounds.left, y: event.clientY - bounds.top}), context, contours, outline);
    if (!choice) return;
    setPicked({identity, id: choice.context, region: choice.region});
    if (choice.region !== undefined) onSelect(choice.region);
    else onDeselect?.(choice.context);
  };
  const sourcePoint = (event: PointerEvent<HTMLDivElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    const point = reviewImagePoint(camera, {x: event.clientX - bounds.left, y: event.clientY - bounds.top});
    return point[0] >= 0 && point[1] >= 0 && point[0] < width && point[1] < height ? point : null;
  };
  const endDrag = (event: PointerEvent<HTMLDivElement>) => {
    if (drawingPointer.current === event.pointerId) {drawingPointer.current = null; if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId); return;}
    if (drag.current?.pointer !== event.pointerId) return;
    suppressClick.current = drag.current.moved;
    drag.current = null; setDragging(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  };
  return <div ref={frameRef} className={[styles.frame, className].filter(Boolean).join(" ")} style={{aspectRatio: `${width} / ${height}`, ...style}} data-beside={margin >= CONTROL_COLUMN && available.height >= VIEW_COLUMN || undefined} data-composite={layers?.length ? outlineTone ?? "marker" : undefined} data-color-by={colorBy && colorBy !== "outline" ? colorBy : undefined} data-review-frame="" aria-busy={loading || saving || (!ready && failedSource !== src)} onKeyDown={event => {
    // The end of a drawing moves the focus to 領域を描画: an Enter still held down must not press it.
    if (event.key === "Enter" && event.repeat && event.target instanceof HTMLButtonElement) {event.preventDefault(); return;}
    if (event.key === "Escape" && draft) {event.preventDefault(); cancelEdit(); return;}
    if (interactionBlocked || stale) return;
    if (draft) {
      // Enter on one of the drawing's own buttons, or on the one beside the reason of a refusal, presses it.
      if (event.key === "Enter" && !editToolbarRef.current?.contains(event.target as Node) && !(event.target as Element).closest("[role=alert]")) {event.preventDefault(); void commitEdit();}
      if (event.key === "Backspace" && draft.operation !== "merge") {event.preventDefault(); setDraft({...draft, polygon: draft.polygon.slice(0, -1)});}
      return;
    }
    if (["ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown"].includes(event.key)) {event.preventDefault(); const next = reviewImageSelection(contours.map(value => value.id), selected, event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 1); if (next !== undefined) onSelect(next);}
    if (event.key === "Delete" && selectedExists && onDelete) {event.preventDefault(); deleteSelected();}
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {event.preventDefault(); if (event.shiftKey ? canRedo : canUndo) void runAction(event.shiftKey ? onRedo : onUndo);}
  }}>
    <div className={styles.viewport} ref={viewportRef} data-dragging={dragging} data-drawing={!!draft && draft.operation !== "merge"} tabIndex={0} aria-label={`${label}の画像操作`}
      onPointerDown={event => {
        if (event.button !== 0) return;
        if (draft) {
          if (draft.sent && performance.now() < opens.current) return;
          if (!blocked && !stale && draft.operation !== "merge") {const point = sourcePoint(event); if (point) {event.preventDefault(); event.currentTarget.focus(); drawingPointer.current = event.pointerId; event.currentTarget.setPointerCapture(event.pointerId); setDraft({...draft, polygon: [...draft.polygon, point]});}}
          return;
        }
        suppressClick.current = false;
        drag.current = {pointer: event.pointerId, x: event.clientX, y: event.clientY, camera, moved: false};
      }}
      onPointerMove={event => {
        if (drawingPointer.current === event.pointerId && draft && !blocked && !stale) {const point = sourcePoint(event); const last = draft.polygon.at(-1); if (point && (!last || Math.hypot(point[0] - last[0], point[1] - last[1]) * camera.scale >= 3)) setDraft({...draft, polygon: [...draft.polygon, point]}); return;}
        const current = drag.current;
        if (!current || current.pointer !== event.pointerId) return;
        const dx = event.clientX - current.x, dy = event.clientY - current.y;
        if (!current.moved && Math.hypot(dx, dy) < 4) return;
        current.moved = true; suppressClick.current = true; setDragging(true);
        if (!event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.setPointerCapture(event.pointerId);
        publishCamera(boundedCamera({...current.camera, x: current.camera.x + dx, y: current.camera.y + dy}, imageSize, available));
      }}
      onPointerUp={endDrag} onPointerCancel={endDrag}
      onPointerLeave={event => {if (drag.current && !drag.current.moved) endDrag(event);}}
      onDoubleClick={event => {if (!draft && !suppressClick.current && onOpen) {event.preventDefault(); onOpen();}}}>
      <svg className={styles.image} role="group" aria-roledescription="画像" aria-label={label} width="100%" height="100%">
        <g transform={`translate(${camera.x} ${camera.y}) scale(${camera.scale})`}>
          {layers?.length ? <>
            <defs>{layers.map((layer, index) => <filter key={layer.src} id={`tint-${index}-${layer.color.slice(1)}`} colorInterpolationFilters="sRGB"><feColorMatrix type="matrix" values={tint(layer.color)}/></filter>)}</defs>
            <rect width={width} height={height} fill="#000"/>
            {layers.map((layer, index) => <image key={layer.src} href={layer.src} width={width} height={height} preserveAspectRatio="xMidYMid meet" filter={`url(#tint-${index}-${layer.color.slice(1)})`} style={{mixBlendMode: "screen"}}
              onLoad={() => {setLoadedLayers(previous => new Set(previous).add(layer.src)); if (layer.src === src) {setLoaded({source: src, frame}); setFailedSource(null);}}}
              onError={() => {if (layer.src === src) setFailedSource(src);}}/>)}
            {!layers.some(layer => layer.src === src) && <image href={src} width={0} height={0} onLoad={() => {setLoaded({source: src, frame}); setFailedSource(null);}} onError={() => setFailedSource(src)}/>}
          </> : <image href={src} width={width} height={height} preserveAspectRatio="xMidYMid meet" onLoad={() => {setLoaded({source: src, frame}); setFailedSource(null);}} onError={() => setFailedSource(src)}/>}
          {visible && context?.map(outline => <polygon key={`context-${outline.id}`} points={outline.points.map(point => point.join(",")).join(" ")} className={outline.id === contextSelected || outline.id === cell?.id ? styles.contextSelected : styles.context} data-context={outline.id === contextSelected ? "selected" : outline.id === cell?.id ? "cell" : undefined} vectorEffect="non-scaling-stroke"
            {...(contextNames && !draft ? {pointerEvents: "all", "data-context-pick": outline.id, onClick: (event: MouseEvent<SVGPolygonElement>) => chooseContext(event, outline.id)} : {pointerEvents: "none"})}/>)}
          {visible && regions.map(region => <path key={region.id} d={region.path} fillRule="evenodd" data-region={region.id} data-classification={classification?.[Number(region.id)]} data-leaving={leaving.includes(Number(region.id)) || undefined} data-pending={correction?.ids.includes(Number(region.id)) || undefined}
            className={(draft?.operation === "merge" ? draft.merged.includes(Number(region.id)) : Number(region.id) === selected) ? styles.selected : styles.outline} vectorEffect="non-scaling-stroke"
            role="button" tabIndex={0} aria-label={`領域 ${region.id}${valueOf(Number(region.id)) !== undefined ? ` · ${values!.label}：${valueOf(Number(region.id))}` : ""}`} aria-pressed={Number(region.id) === selected}
            onPointerEnter={values ? () => setHovered(Number(region.id)) : undefined} onPointerLeave={values ? () => setHovered(current => current === Number(region.id) ? undefined : current) : undefined}
            onClick={event => {event.stopPropagation(); chooseRegion(Number(region.id));}}
            onKeyDown={event => {if ((!draft && event.key === "Enter") || (event.key === " " && (!draft || draft.operation === "merge"))) {event.preventDefault(); event.stopPropagation(); chooseRegion(Number(region.id));}}}/>) }
          {visible && fills?.map(fill => <polygon key={`fill-${fill.id}-${fill.points.length}-${fill.points[0]?.join(",")}`} points={fill.points.map(point => point.join(",")).join(" ")} className={styles.fill} vectorEffect="non-scaling-stroke" pointerEvents="none"/>)}
          {valuesShown && valuePlacement.placed.map(label => label.id === ownerOf(selected) && valueOf(selected) !== undefined || label.id === ownerOf(hovered) ? null : <text key={`value-${label.id}`} x={label.x} y={label.y} className={label.excluded ? styles.valueExcluded : styles.value} data-value={label.id} fontSize={VALUE_FONT_PX / camera.scale} strokeWidth={3 / camera.scale} textAnchor="middle" dominantBaseline="central" pointerEvents="none">{label.text}</text>)}
          {visible && selectedAnchor && (() => {const text = valueOf(selected) !== undefined ? `${ownerOf(selected)} · ${valueOf(selected)}` : `${selected}`, at = valueOf(selected) !== undefined ? besideRegion(ownerOf(selected), selectedAnchor, text) : selectedAnchor;
            return at && <text x={at.x} y={at.y} className={styles.number} pointerEvents="none" fontSize={13 / camera.scale} strokeWidth={3 / camera.scale} textAnchor="middle" dominantBaseline="central" data-selected-value={valueOf(selected) !== undefined ? "" : undefined}>{text}</text>;})()}
          {visible && hoveredAnchor && valueOf(hovered) !== undefined && !(owners && ownerOf(hovered) === ownerOf(selected)) && (() => {const text = `${ownerOf(hovered)} · ${valueOf(hovered)}`, at = besideRegion(ownerOf(hovered), hoveredAnchor, text);
            return at && <text x={at.x} y={at.y} className={styles.number} fontSize={13 / camera.scale} strokeWidth={3 / camera.scale} textAnchor="middle" dominantBaseline="central" pointerEvents="none">{text}</text>;})()}
          {backgroundPolygon && !backgroundEdit && <polygon points={backgroundPolygon.map(point=>point.join(",")).join(" ")} fill="rgba(255,204,64,0.12)" stroke="#ffcc40" strokeWidth="1.5" strokeDasharray="4 3" vectorEffect="non-scaling-stroke" pointerEvents="none"/>}
          {visible && !!correction?.polygon.length && <polygon points={correction.polygon.map(point => point.join(",")).join(" ")} className={styles.pending} data-pending vectorEffect="non-scaling-stroke"/>}
          {refused && draft && draft.sent !== refused.id && refused.polygon.length > 0 && <polygon points={refused.polygon.map(point => point.join(",")).join(" ")} className={styles.draft} data-kept vectorEffect="non-scaling-stroke"/>}
          {visible && coming.map((points, index) => <polygon key={`coming-${index}`} points={points.map(point => point.join(",")).join(" ")} className={styles.sent} data-sent vectorEffect="non-scaling-stroke"/>)}
          {draft && !stale && draft.operation !== "merge" && <polygon points={draft.polygon.map(point => point.join(",")).join(" ")} className={styles.draft} vectorEffect="non-scaling-stroke"/>}
        </g>
      </svg>
      {visible && !!legend?.length && <ul ref={legendRef} className={styles.legend} aria-label={`${label}の色分け`}>{legend.map(item => <li key={item.key} data-legend={item.key}><span aria-hidden="true"/>{item.label}{item.count !== undefined ? ` ${item.count}` : ""}</li>)}</ul>}
      {contextNames && <p className={styles.notice} role="status" data-cell={cell?.id}>{cell ? `${contextLabel(contextNames, cell.id, cell.regions)}${values?.text(cell.id) !== undefined && owners && !quiet ? ` · ${values.label}：${values.text(cell.id)}` : ""}` : ""}</p>}
      {/* What the number beside a region is: 「核 12 · 核小体面積割合：13.4%」 (#317 B6). */}
      {values && !contextNames && visible && <p className={styles.notice} role="status">{(() => {const id = hoveredAnchor && valueOf(hovered) !== undefined ? hovered : valueOf(selected) !== undefined ? selected : undefined;
        return id === undefined ? "" : `${id} · ${values.label}：${valueOf(id)}`;})()}</p>}
      {atLimit && visible && !quiet && <span className={styles.atLimit} role="img" aria-label={atLimit.said} data-at-limit={atLimit.stain ? "stain" : ""}><AtLimitIcon/><span>{atLimit.stain && <><b>{atLimit.stain}</b>：</>}{atLimit.text}</span></span>}
      {failedSource === src && <p className={styles.error} role="alert">画像を読み込めませんでした</p>}
      {(error || stale || whyNot.length > 0) && <p className={styles.error} role="alert">{stale ? "画像または領域が更新されました。描画を取り消してから再編集してください。" : whyNot.map(([what, why], index) => `${what}${why === whyNot[index + 1]?.[1] ? "" : why}`).join("") || error}
        {!stale && [undeleted, refused].some(one => one?.reload) && onReload && <button type="button" onPointerDown={event => event.stopPropagation()} onClick={onReload}>再読み込み</button>}</p>}
    </div>
    <div ref={toolbarRef} className={[styles.toolbar, margin >= CONTROL_COLUMN && available.height >= VIEW_COLUMN ? styles.beside : ""].join(" ")} role="toolbar" aria-label={`${label}の表示操作`}>
      <button type="button" title="縮小" aria-label="縮小" disabled={!measured || camera.scale <= whole.scale} onClick={() => changeZoom(1 / 1.5)}>−</button>
      <span className={styles.zoom}>{zoomLabel ?? "–"}</span>
      <button type="button" title="拡大" aria-label="拡大" disabled={!measured} onClick={() => changeZoom(1.5)}>＋</button>
      <button type="button" title="画像全体を表示" aria-label="画像全体を表示" onClick={() => {setWholeView(true); publishCamera(null);}}><Icon kind="fit"/></button>
      <button type="button" title="輪郭の表示" aria-label="輪郭の表示" aria-pressed={visible} disabled={!showMasks || regions.length === 0} onClick={() => setMasksEnabled(value => !value)}><Icon kind="layers"/></button>
      {/* 値 (#317 B6): every value on the image, on by default; when some are omitted it says how many are written of
          those in view, which magnifying brings back. One control, so the toolbar keeps its width. */}
      {everyValue && valueItems.length > 0 && <button type="button" className={styles.valueToggle}
        title={omitted > 0 ? `${values!.label}の値を画像に表示（${valuePlacement.placed.length} / ${valuePlacement.shown}。拡大するとすべて出ます）` : `${values!.label}の値を画像に表示`}
        aria-label={omitted > 0 ? `${values!.label}の値を画像に表示。表示中 ${valuePlacement.placed.length} / ${valuePlacement.shown}。拡大するとすべて出ます` : `${values!.label}の値を画像に表示`}
        aria-pressed={valuesShown || quiet && valuesEnabled} disabled={!showMasks || !!draft} onClick={() => setValuesEnabled(value => !value)}>値{omitted > 0 && <span className={styles.valueCount} data-value-count="">{valuePlacement.placed.length}/{valuePlacement.shown}</span>}</button>}
      {onOpen && <button type="button" title="この画像を大きく表示" aria-label="この画像を大きく表示" disabled={!!draft} onClick={onOpen}><Icon kind="open"/></button>}
    </div>
    {(onEdit || onDelete || onUndo || onRedo || backgroundEdit) && <div ref={editToolbarRef} className={[styles.toolbar, styles.editToolbar, draft ? "" : margin >= 2 * CONTROL_COLUMN && available.height >= TOOL_COLUMN ? styles.besideSecond : margin >= CONTROL_COLUMN && available.height >= BOTH_IN_ONE ? styles.besideBelow : ""].join(" ")} role="toolbar" aria-label={`${label}の領域編集`}>
      {/* Keyed apart: a button of the drawing never becomes another one that keeps its focus. */}
      {draft ? <Fragment key="drawing">
        <span className={styles.mode}>{stale ? "描画の取り消し" : draft.operation === "background" ? "背景を囲む" : draft.operation === "merge" ? `結合 · ${draft.merged.length} 領域` : draft.operation === "split" ? "切り離す部分を囲む" : draft.operation === "replace" ? "輪郭を再描画" : "領域を描画"}</span>
        {draft.operation !== "merge" && <button type="button" title="1点戻す" aria-label="1点戻す" disabled={blocked || !draft.polygon.length} onClick={() => setDraft({...draft, polygon: draft.polygon.slice(0, -1)})}><Icon kind="undo"/></button>}
        <button type="button" title="描画を保存" aria-label="描画を保存" disabled={!canSave} onClick={() => void commitEdit()}><Icon kind="save"/></button>
        <button type="button" title="描画の取り消し" aria-label="描画の取り消し" disabled={saving} onClick={cancelEdit}><Icon kind="cancel"/></button>
      </Fragment> : <Fragment key="tools">
        {onEdit && <button ref={drawButton} type="button" title="領域を描画" aria-label="領域を描画" disabled={blocked} onClick={() => startEdit("add")}><Icon kind="add"/></button>}
        {onEdit && selectedExists && ([{operation: "replace", title: "輪郭を再描画"}, {operation: "split", title: "領域を分割"}, {operation: "merge", title: "領域を結合"}] as const).map(({operation, title}) => <button key={operation} type="button" title={locked ? HELD : title} aria-label={title} disabled={blocked} aria-disabled={locked || undefined} onClick={() => startEdit(operation)}><Icon kind={operation}/></button>)}
        {onDelete && selectedExists && <button type="button" title={locked ? HELD : "選択領域を削除"} aria-label="選択領域を削除" disabled={blocked} aria-disabled={locked || undefined} onClick={deleteSelected}><Icon kind="delete"/></button>}
        {onUndo && <button type="button" title="元に戻す" aria-label="元に戻す" disabled={blocked || !canUndo} onClick={() => void runAction(onUndo)}><Icon kind="undo"/></button>}
        {onRedo && <button type="button" title="やり直す" aria-label="やり直す" disabled={blocked || !canRedo} onClick={() => void runAction(onRedo)}><Icon kind="redo"/></button>}
      </Fragment>}
    </div>}
  </div>;
}

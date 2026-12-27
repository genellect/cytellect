"use client";
import {useSearchParams} from "next/navigation";
import {useEffect, useEffectEvent, useMemo, useRef, useState, type DragEvent} from "react";
import {droppedFiles} from "@/lib/workspace/dropped-files";
import {brightness} from "@/lib/flow/brightness";
import {madeBySame, saidOf} from "@/lib/flow/by-table";
import {EMPTY, apart, columnKey, gridOf, moveTo, setControl, nameStain, shiftLimit, tidy, together, type Experiment, type ImagePlace} from "@/lib/flow/experiment";
import {allPairs, pairsOf, togglePair, withoutPairs} from "@/lib/flow/pairs";
import {fromReading} from "@/lib/flow/from-reading";
import {columnsSaid, countedBy} from "@/lib/flow/table-said";
import {isOpen, namesOf, offerOf, readNames} from "@/lib/flow/image-names";
import {axisNote} from "@/lib/flow/image-reading";
import {placesLike, planWith} from "@/lib/flow/joined-images";
import {imagesOf, type AxisGroup, type Live} from "@/lib/flow/figure";
import {measuresOf, nuclearIn, positiveChannel, stainsOf, type Selection} from "@/lib/flow/measures";
import {keepFigure} from "@/lib/flow/save-figure";
import {useActions} from "@/lib/flow/use-actions";
import {useFollowing, useLive, type LiveRequest} from "@/lib/flow/use-live";
import {useTable} from "@/lib/flow/use-table";
import {useTableReading} from "@/lib/flow/use-table-reading";
import {automaticSetup, undecidedNuclei, type SetupField} from "@/lib/workspace/automatic-setup";
import {planOf} from "@/lib/workspace/import-plan";
import {underWay} from "@/lib/workspace/imports";
import {loadReviewPreview, type ReviewData} from "@/lib/workspace/review-preview";
import {useImports} from "@/lib/workspace/use-imports";
import {NEW_WORKSPACE, useWorkspaceRuntime} from "@/lib/workspace/use-workspace-runtime";
import {ImportReport} from "@/components/workspace/imports/ImportReport";
import {Analyses} from "./Analyses";
import {FigurePanel} from "./FigurePanel";
import {Guard} from "./Guard";
import {ImagesPanel, standing, type ImageView} from "./ImagesPanel";
import {Menu} from "./Menu";
import {OpenedImage} from "./OpenedImage";
import {PASTE, PasteAgain, PastedTableLine} from "./PastedTable";
import {ReadingMenu} from "./ReadingMenu";
import {Stains} from "./Stains";
import {Thumbnail} from "./Thumbnail";
import {TableAiMenu} from "./TableAi";
import {useUngrouped} from "./Ungrouped";
import styles from "./flow.module.css";

const NUCLEAR = "#3f86ff", COLOURS = ["#4fd36a", "#ff4fb3", "#ffc23d", "#3fd9e6"];
/** The images of this screen are loaded when they come into view (pictures.ts), not with the workspace. */
const WITHOUT_PICTURES = {loadPreview: ((id, fields, options) => loadReviewPreview(id, fields, {...options, pictures: false})) as typeof loadReviewPreview};

/** The most measures that one answer holds (LiveComparisonRequest); of images with very many stains, the last have no small figure. */
const ASKED = 16;
/** The most pairs that one comparison holds (Contrasts, experiment_layout.py). */
const PAIRS = 100;
const NONE: ReadonlySet<number> = new Set();
/** The positive nuclei of every image, where the figure counts these: the same sets for the same answer. */
const sets = new WeakMap<Live, ReadonlyMap<string, ReadonlySet<number>>>();
function positiveNuclei(live: Live | null): ReadonlyMap<string, ReadonlySet<number>> | null {
  if (!live?.positive) return null;
  const before = sets.get(live);
  if (before) return before;
  const found = new Map(live.images.map(image => [image, new Set<number>()])), {image, region, positive} = live.positive.nuclei;
  image.forEach((at, index) => {if (positive[index]) found.get(live.images[at])!.add(region[index]);});
  sets.set(live, found);
  return found;
}

/** The height of an element, followed when it changes; before it is known, that of a small screen. */
function useHeight<T extends HTMLElement>() {
  const [height, setHeight] = useState(560), [element, setElement] = useState<T | null>(null);
  useEffect(() => {
    if (!element) return;
    // Where the page scrolls as a whole (flow.module.css), a panel is as high as what is in it: then most of the window.
    const fixed = window.matchMedia("(min-width:1101px) and (min-height:620px)");
    const measure = () => setHeight(fixed.matches ? element.clientHeight : Math.round(window.innerHeight * .8)), observer = new ResizeObserver(measure);
    observer.observe(element);
    fixed.addEventListener("change", measure);
    return () => {observer.disconnect();fixed.removeEventListener("change", measure);};
  }, [element]);
  return [setElement, height] as const;
}

/** Why an image that could not be measured is not in a figure that was kept. It stays where it stands, to be tried again. */
const UNMEASURED = "輪郭を検出できなかった";
/** The images of the experiment, those of them that are used and those that were left out; the same lists until the workspace changes. */
const useImages = (data: ReviewData | null) => useMemo(() => {
  const fields = (data?.fields ?? []).filter(field => field.kind !== "reference"), out = fields.filter(field => field.exclusionReason && field.exclusionReason !== UNMEASURED);
  return {fields, used: fields.filter(field => !out.includes(field)), out};
}, [data]);

/** Images on the left, the figure on the right (docs/drafts/researcher-flow/plan.md §3). It opens at /workspace?view=flow
 * until it can do what the present screens do. */
export function FlowWorkspace() {
  const id = useSearchParams().get("id") || undefined, r = useWorkspaceRuntime(id, WITHOUT_PICTURES);
  // The experiment of the workspace that is open: what was saved, until the screen has it nothing is placed or saved anew.
  const [held, setHeld] = useState<{workspace: string | undefined; experiment: Experiment}>({workspace: undefined, experiment: EMPTY}), known = !!r.workspaceId && held.workspace === r.workspaceId;
  const [opened, setOpened] = useState<string | null>(null), [region, setRegion] = useState<number | null>(null), [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  // The slider of the positive nuclei while it moves, and until the figure has what it says.
  const [slid, setSlid] = useState<{channel: string; shift: number; moving: boolean} | null>(null);
  const [looked, setLooked] = useState<ReadonlySet<string> | null>(null);
  const undo = useRef<Array<() => void | Promise<void>>>([]), [undos, setUndos] = useState(0);
  const files = useRef<HTMLInputElement>(null), folder = useRef<HTMLInputElement>(null), [panel, height] = useHeight<HTMLElement>();
  const {data, adapter} = r, {fields, used, out} = useImages(data);
  // The detection of further images goes on beside what the researcher does; everything else is waited for.
  const {act, acting} = useActions(!r.loading && (!r.busy || r.detecting)), soon = (task: () => Promise<unknown>) => void act(task).catch(() => {/* The runtime says what went wrong. */});

  useEffect(() => {
    if ((id && id !== NEW_WORKSPACE) || !r.workspaceId || r.busy) return;
    const url = new URL(window.location.href);
    url.searchParams.set("id", r.workspaceId);
    window.history.replaceState(window.history.state, "", url);
  }, [id, r.workspaceId, r.busy]);
  const open = useEffectEvent(() => {
    const own = r.experiment() as unknown as Experiment | null;
    setHeld({workspace: r.workspaceId, experiment: own?.version === "2.0.0" ? own : EMPTY});
    undo.current = [];setUndos(0);setOpened(null);setSelected(new Set());
  });
  useEffect(() => {if (!r.loading && r.workspaceId && !known) open();}, [r.loading, r.workspaceId, known]);

  const remember = (step: () => void | Promise<void>) => {undo.current.push(step);setUndos(undo.current.length);};
  const forget = (step: () => void | Promise<void>) => {undo.current = undo.current.filter(own => own !== step);setUndos(undo.current.length);};
  const back = () => {const step = undo.current.pop();setUndos(undo.current.length);void step?.();};
  const undoKey = useEffectEvent((event: globalThis.KeyboardEvent) => {
    if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === "z" && !(event.target as HTMLElement).closest?.("input, textarea, [contenteditable]")) {event.preventDefault();back();}
  });
  useEffect(() => {const key = (event: globalThis.KeyboardEvent) => undoKey(event);window.addEventListener("keydown", key);return () => window.removeEventListener("keydown", key);}, []);
  // The files that each image was read from, with their folders: they tell its group and run.
  const names = useMemo(() => new Map<string, readonly string[]>([...(data ? adapter.selection()?.entries ?? [] : []).flatMap(entry => entry.field_id && entry.intake ? [[entry.field_id, entry.intake.names] as const] : []),
    ...(data?.fields ?? []).flatMap(({id: own, paths, read}) => paths ? [[own, namesOf(paths, read?.how.position)] as const] : [])]), [adapter, data]);
  const setupFields: SetupField[] = used.map(({id: own, label, channels, nuclearChannelId}) => ({id: own, label, channels, paths: [...names.get(own) ?? []], nuclearChannelId}));
  const imports = useImports(r, planOf), {views, promised} = imports, saved = held.experiment;
  /** Images that are read, and that this screen has not loaded yet. Until it has them they are still to come: what the
   * names of a part of the images tell is another experiment. */
  const arriving = useMemo(() => {
    const here = new Set(data?.fields.map(({id: own}) => own));
    return views.flatMap(view => view.fields).filter(({field_id}) => !here.has(field_id));
  }, [views, data]), coming = imports.under !== null || arriving.length > 0;
  /** An image that was read in another way takes the place of the one before, also where the researcher had put it. Several
   * that became one take the place that they had together. */
  const succeeded = useMemo(() => {
    const here = new Set(fields.map(({id: own}) => own)), places: Record<string, ImagePlace> = {...saved.fields};
    let changed = false;
    for (const {field_id, replaces} of views.flatMap(view => view.fields)) {
      const before = here.has(field_id) ? (replaces ?? []).filter(old => places[old] && !here.has(old)) : [];
      if (!before.length) continue;
      const held = before.map(old => places[old]), one = <K extends keyof ImagePlace>(key: K) => held.every(place => place[key] === held[0][key]) ? held[0][key] : null;
      if (!places[field_id]) places[field_id] = {group_id: one("group_id"), level_id: one("level_id"), unit_id: one("unit_id")};
      changed = true;
    }
    if (!changed) return saved;
    for (const {field_id, replaces} of views.flatMap(view => view.fields)) if (here.has(field_id)) for (const old of replaces ?? []) if (!here.has(old)) delete places[old];
    return tidy({...saved, fields: places});
  }, [saved, views, fields]);
  const complete = fields.every(field => succeeded.fields?.[field.id]);
  // The names are compared with each other, also with those of the images that are still to come. Until all are here their
  // places are shown and not saved.
  const images = useMemo(() => [...fields.map(({id: own, label}) => ({id: own, paths: names.get(own) ?? [label]})), ...arriving.map(({field_id, path}) => ({id: field_id, paths: [path]})), ...promised.map(paths => ({id: `coming ${paths[0]}`, paths}))], [fields, names, arriving, promised]);
  const reading = useMemo(() => !complete || isOpen(succeeded) ? readNames(images) : null, [complete, succeeded, images]);
  const placed = useMemo(() => complete || !reading ? succeeded : fromReading(reading, succeeded), [complete, reading, succeeded]);
  const experiment = known ? placed : saved;
  const keep = (next: Experiment) => {setHeld({workspace: r.workspaceId, experiment: next});void r.keepExperiment(next);};
  /** A change by the researcher, which can be taken back. */
  const change = (next: Experiment) => {
    if (next === experiment) return;
    const before = experiment;
    remember(() => keep(before));
    keep(next);
  };
  const place = useEffectEvent(() => keep(experiment)), unsaved = known && !r.loading && !coming && experiment !== saved;
  useEffect(() => {if (unsaved) place();}, [unsaved]);
  // The researcher's own table divides the images that are here, whatever their names say; what the names say is saved before it.
  const mine = useMemo(() => {const own = new Set(used.map(({id: at}) => at));return images.filter(({id: at}) => own.has(at));}, [images, used]), settled = known && !coming && !r.loading && !unsaved;
  const tableReading = useTableReading({workspace: known ? r.workspaceId : undefined, experiment, images: mine, ready: settled, change, attach: next => setHeld({workspace: r.workspaceId, experiment: next}), selecting: selected.size > 0}), pasted = useTable({experiment, images: mine, ready: settled, change, onTaken: tableReading.onTaken});
  const said = useMemo(() => pasted.made && saidOf(experiment, pasted.made, mine.map(({id: own}) => own)), [pasted.made, experiment, mine]), [pasting, setPasting] = useState(false), [noteHeight, setNoteHeight] = useState(0);

  // Which colour shows the nuclei is read from the names of the stains; then the nuclei are found, and the outlines are used as they are.
  const setup = r.loading ? null : automaticSetup(setupFields, null), undecided = undecidedNuclei(setupFields)[0], nuclearSetup = setup?.nuclear.length ? JSON.stringify(setup.nuclear) : "";
  const tried = useRef("");
  const settle = useEffectEvent(() => {tried.current = nuclearSetup;void r.applySetup({nuclear: JSON.parse(nuclearSetup), design: null}).catch(() => {tried.current = "";});});
  const free = !r.busy && !r.loading && !acting && !r.error;
  useEffect(() => {if (nuclearSetup && tried.current !== nuclearSetup && free) settle();}, [nuclearSetup, free]);
  const waits = used.filter(field => !r.currentResult(field.id, "nuclei") && !r.shownCandidate(field.id, "nuclei") && !r.progress[field.id]).map(({id: own}) => own).filter(own => r.canDetectNuclei(own));
  const failed = (own: string) => !!r.progress[own]?.startsWith("失敗");
  const detect = useEffectEvent(() => {void r.detectNuclei(waits).catch(() => {});});
  const waiting = waits.join("\n");
  useEffect(() => {if (waiting && !nuclearSetup && free) detect();}, [waiting, nuclearSetup, free]);
  const adoption = r.adoption("nuclei"), ready = adoption?.state === "ready";
  const take = useEffectEvent(() => {void r.acceptRun("nuclei").catch(() => {});});
  useEffect(() => {if (ready && free) take();}, [ready, free]);

  const results = new Map(fields.map(field => [field.id, r.currentResult(field.id, "nuclei") ?? r.shownCandidate(field.id, "nuclei")]));
  const stains = stainsOf(used, experiment.stains), measured = used.filter(field => results.get(field.id)), unmeasured = used.filter(field => !results.get(field.id) && (field.exclusionReason || failed(field.id)));
  // An image whose nuclei could not be found says so where it stands: a message about nothing else goes, and the others go on.
  const covered = !!r.error && r.error.split("\n").every(line => unmeasured.some(({label}) => line.startsWith(`${label}：`))), dismiss = useEffectEvent(() => r.dismissError());
  useEffect(() => {if (covered) dismiss();}, [covered]);
  const offered = measuresOf(stains, {sized: measured.length > 0 && measured.every(field => field.pixelSizeUm), shifts: experiment.shifts}), measure = offered.find(({key}) => key === experiment.measure) ?? offered[0];
  const measures = measure ? [measure, ...offered.filter(own => own !== measure)] : [];
  const request: LiveRequest | null = known && !r.loading && measured.length && measures.length ? {experiment, images: measured.map(field => ({field_id: field.id, revision_id: results.get(field.id)!.revision})), measures: measures.slice(0, ASKED).map(({selection}) => ({selection, method: "automatic", p_from: experiment.p_from ?? 3})), contrasts: null} : null;
  const live = useLive(r.workspaceId, request);
  // While the slider moves, the figure and the outlines follow it, and nothing is kept before it is let go.
  const counted = measure ? positiveChannel(measure.selection) : null, limit = counted ? experiment.shifts?.[counted] ?? 0 : 0, answered = live.answer?.comparisons[0] ?? null;
  const ahead = !!slid && slid.channel === counted && (slid.moving || slid.shift === limit && !!answered && typeof answered === "object" && answered.positive?.shift !== limit);
  const following = useFollowing(r.workspaceId, ahead && request && measure ? {...request, measures: [{...request.measures[0], selection: {...measure.selection, positivity: {gate_protocol: "positive-nuclei/1.0.0", channel_id: counted, shift: slid.shift}} as Selection}]} : null);
  const figure = ahead && following ? following.comparisons[0] : answered, answers = measures.map((_, index) => index ? live.answer?.comparisons[index] ?? null : figure);
  const lead = figure && typeof figure === "object" ? figure : null, positives = positiveNuclei(lead);
  const positiveIn = (own: string) => positives ? positives.get(own) ?? NONE : null;

  // Until the researcher chooses: the nuclei and the stain that is measured (all of them while nobody knows the nuclei).
  const shown = measure?.selection.source === "region" ? measure.selection.channel_id : counted, seen = looked ?? (stains.nuclear ? new Set([stains.nuclear.id, shown ?? stains.nuclear.id]) : new Set(stains.others.map(({id: own}) => own)));
  const look = (own: string, on: boolean) => {const next = new Set(seen);if (on) next.add(own);else next.delete(own);setLooked(next);};
  const colours = new Map([...stains.nuclear ? [[stains.nuclear.id, NUCLEAR] as const] : [], ...stains.others.map(({id: own}, index) => [own, COLOURS[index % COLOURS.length]] as const)]);
  const shownStains = [...colours].filter(([own]) => seen.has(own)).map(([own, color]) => ({id: own, color}));
  /** The nuclei are found in another colour; what was found and corrected in the one before stays with it. */
  const showNuclei = (channel: string) => {
    const before = stains.nuclear?.id, kept = used.flatMap(({id: own}) => {const result = r.currentResult(own, "nuclei");return result ? [{field: own, revision: result.revision}] : [];});
    if (before) remember(() => soon(() => r.showNuclei(nuclearIn(used, before), kept)));
    setLooked(null);soon(() => r.showNuclei(nuclearIn(used, channel)));
  };
  const offer = known && !coming && !r.loading ? offerOf(reading?.proposal ?? null, experiment) : null;
  const grid = gridOf(experiment, used.map(({id: own}) => own)), levels = new Map(experiment.second?.levels.map(({id: own, label}) => [own, label])), labels = new Map(experiment.groups.map(({id: own, label}) => [own, label]));
  const groups: AxisGroup[] = (live.answer?.groups ?? []).filter(({group_id, level_id}) => !group_id && !level_id || grid.columns.some(({key}) => key === columnKey(group_id, level_id)))
    .map(({condition, group_id, level_id}) => {const level = level_id ? levels.get(level_id) ?? null : null;return {condition, label: group_id ? labels.get(group_id) ?? condition : level ?? "全部の画像", level: group_id ? level : null};});
  const compared = live.answer?.groups ?? [], named = (condition: string) => compared.find(group => group.condition === condition)!;
  const pairs = lead && compared.length > 2 ? {chosen: !!experiment.contrasts, control: !!experiment.control_group_id, onBack: () => change(withoutPairs(experiment)),
    onToggle: (one: string, other: string) => change(togglePair(experiment, pairsOf(experiment, lead, compared), named(one), named(other), compared)),
    onAll: compared.length * (compared.length - 1) / 2 <= PAIRS ? () => change(allPairs(experiment, compared)) : null} : null;
  // What the figure on the screen does not hold, and the design that it was made of.
  const otherwise = live.answer?.measured_otherwise ?? [], shownWith = live.answer?.experiment_sha256 ?? "";
  // An answer without them (another version of the service) is a fault of the figure alone, not of the images beside it.
  const inFigure = new Map((live.answer?.units ?? []).map(({unit_id, unit}) => [unit_id, unit])), runs = (experiment.units ?? []).map(({id: own, label}) => inFigure.get(own) ?? label), divides = pasted.made && columnsSaid(experiment, pasted.made, mine.map(({id: own}) => own)), counts = countedBy(experiment, pasted.made), field = fields.find(({id: own}) => own === opened) ?? null, result = field ? results.get(field.id) : undefined;
  const help = useUngrouped({images: mine, open: known && !coming && grid.loose.length > 0, pasted, groupOf: own => labels.get(experiment.fields?.[own]?.group_id ?? "") ?? "", selected, onSelect: setSelected});
  const placeOf = (own: string) => {const at = experiment.fields?.[own];return [at?.level_id ? levels.get(at.level_id) : "", at?.group_id ? labels.get(at.group_id) : "群が不明", at?.unit_id ? experiment.units?.find(unit => unit.id === at.unit_id)?.label : ""].filter(Boolean).join(" ・ ");};
  const view = (own: string): ImageView => {const known = results.get(own);return {outlines: known?.masks.regions, positive: known ? positiveIn(own) : null, count: known ? new Set(known.masks.regions.map(({id: at}) => at)).size : null, state: known ? null : unmeasured.some(({id: at}) => at === own) ? "failed" : "wait"};};
  const targets = selected.size ? [...selected] : field ? [field.id] : [];
  const leaveOut = (images: readonly string[], out: boolean) => soon(async () => {for (const own of images) await r.excludeField(own, out ? "研究者が外した" : null);});
  const leave = (images: readonly string[]) => {remember(() => leaveOut(images, false));leaveOut(images, true);};
  /** The outlines of an image as they are when its turn comes: an action before this one may have changed them. */
  const nuclei = (own: string) => {const known = r.currentResult(own, "nuclei");if (!known) throw new Error("この画像の輪郭は、いま作り直している");return known.revision;};
  const correct = async (own: string, task: (revision: string) => Promise<unknown>) => {
    // Taken back in the order in which it was asked for, whatever comes first of its answer and the next action.
    let before = "";
    const step = () => {if (before) soon(() => r.takeOutlines([{field: own, revision: before}]));};
    remember(step);
    try {await act(() => {before = nuclei(own);return task(before);});} catch (error) {forget(step);throw error;}
  };
  /** The ticked images are colours of one place that were saved apart: they and all places named alike become one image each. */
  const joining = (() => {
    const own = used.filter(({id: at}) => selected.has(at)), [from] = own.map(({read}) => read?.how.import_id);
    if (own.length < 2 || !from || coming || own.some(({read, paths}) => read?.how.import_id !== from || paths?.length !== 1)) return null;
    const images = fields.flatMap(({read, paths}) => read?.how.import_id === from && paths ? [paths] : []), places = placesLike(own.map(({paths}) => paths![0]), images);
    return places.length ? {from, images, places} : null;
  })();
  const join = ({from, images, places}: NonNullable<typeof joining>) => {
    const plan = planOf(images.flat()), before = planWith(plan, images, []), was = experiment, own = fields.filter(({read}) => read?.how.import_id === from);
    const held = new Map(own.flatMap(({id: at, paths}) => paths && was.fields?.[at] ? [[paths[0], was.fields[at]] as const] : [])), others = Object.entries(was.fields ?? {}).filter(([at]) => !own.some(({id: known}) => known === at));
    remember(async () => {
      await imports.arrange(from, before);
      // Taken apart again they are other images for the service: each gets the place back that its file had.
      const back = imports.getSnapshot().views.find(({id: at}) => at === from)?.fields ?? [];
      keep({...was, fields: Object.fromEntries([...others, ...back.flatMap(({field_id, path}) => held.has(path) ? [[field_id, held.get(path)!] as const] : [])])});
    });
    setSelected(new Set());void imports.arrange(from, planWith(plan, images, places));
  };
  useEffect(() => brightness.use(new Set(used.map(({id: own}) => own))), [used]);
  const control = experiment.groups.find(({id: own}) => own === experiment.control_group_id);
  const adopted = !!field && !!r.currentResult(field.id, "nuclei"), animal = experiment.unit === "animal";
  const tools = <>
    <Menu label="群を変える" disabled={!targets.length} choices={[...experiment.groups.map(({id: own, label}) => ({key: own, label, chosen: targets.every(image => experiment.fields?.[image]?.group_id === own), onChoose: () => change(moveTo(experiment, targets, "groups", label))})), {key: "table", label: PASTE, onChoose: () => {setSelected(new Set());setPasting(true);}}]} onName={text => change(moveTo(experiment, targets, "groups", text))} named="新しい群"/>
    <Menu label={animal ? "個体を変える" : "実験回を変える"} disabled={!targets.length} choices={[...(animal ? [] : experiment.units ?? []).map(({id: own, label}) => ({key: own, label, chosen: targets.every(image => experiment.fields?.[image]?.unit_id === own), onChoose: () => change(moveTo(experiment, targets, "units", label))})),
      {key: "apart", label: "1 枚ずつ別の個体にする", onChoose: () => change(apart(experiment, targets))}]} onName={text => change(together(experiment, targets, experiment.unit, text))} named={animal ? "同じ個体にする名前" : "新しい実験回"}/>
    {joining && <button type="button" className={styles.button} onClick={() => join(joining)}>1 つの視野にまとめる{joining.places.length > 1 ? `（${joining.places.length} か所）` : ""}</button>}
    <button type="button" className={styles.button} disabled={!targets.length} onClick={() => {leave(targets);setSelected(new Set());if (field && targets.includes(field.id)) setOpened(null);}}>外す</button>
  </>;
  const drop = {onDragOver: (event: DragEvent) => {if (event.dataTransfer.types.includes("Files")) event.preventDefault();}, onDrop: (event: DragEvent) => {if (!event.dataTransfer.types.includes("Files")) return;event.preventDefault();void droppedFiles(event.dataTransfer).then(imports.add);}};
  useEffect(() => {folder.current?.setAttribute("webkitdirectory", "");}, []);
  const inputs = <>
    <input ref={files} type="file" multiple hidden onChange={event => {if (event.target.files) void imports.add(event.target.files);event.target.value = "";}}/>
    <input ref={folder} type="file" multiple hidden onChange={event => {if (event.target.files) void imports.add(event.target.files);event.target.value = "";}}/>
  </>;
  const show = (own: string | null, at: number | null = null) => {setOpened(own);setRegion(at);};
  const order = standing(grid), at = opened ? order.indexOf(opened) : -1;
  // The open image stays open when it is read in another way.
  const successor = opened && !fields.some(({id: own}) => own === opened) ? views.flatMap(view => view.fields).find(({replaces}) => replaces?.includes(opened))?.field_id : undefined;
  if (successor && fields.some(({id: own}) => own === successor)) setOpened(successor);
  const report = <ImportReport state={imports} onComplete={(own, chosen) => void imports.complete(own, chosen)} onResume={own => void imports.resume(own)} onUse={(own, pictures) => void imports.use(own, pictures)}/>, done = used.length - measured.length - unmeasured.length;
  // Images whose nuclear colour nobody knows wait for the researcher, not for the computer.
  const asks = undecided ? undecided.fields : 0, first = undecided && used.find(({id: own}) => own === undecided.fieldId);
  const status = r.loading ? "開いている" : coming ? underWay(imports) || "画像を読み取り中" : done > asks ? `輪郭を検出中：${measured.length} / ${used.length - asks - unmeasured.length} 枚` : used.length && !done ? unmeasured.length ? `${measured.length} 枚を測定済み、${unmeasured.length} 枚は輪郭を検出できなかった` : `${used.length} 枚すべて測定済み` : "";
  return <div className={styles.screen} {...drop}>
    <header className={styles.header}><a href="/">cytellect</a><span>{data?.title}</span>
      {fields.length > 0 && <nav><button type="button" className={styles.button} disabled={!undos} onClick={back}>1 つ戻す</button><Analyses current={r.workspaceId}/><a className={styles.button} href={`/workspace?view=flow&id=${NEW_WORKSPACE}`}>新しい解析</a><button type="button" className={styles.button} onClick={() => files.current?.click()}>画像を追加</button><button type="button" className={styles.button} onClick={() => folder.current?.click()}>フォルダーを追加</button><TableAiMenu reading={tableReading}/></nav>}</header>
    {inputs}
    {r.error && <p className={styles.error} role="alert">{r.error}<button type="button" className={styles.button} onClick={() => r.dismissError()}>閉じる</button></p>}
    {!fields.length ? <main className={styles.start}><h1>画像を入れると、図が出る</h1>{r.loading ? <p role="status">読み込み中</p> : status ? <p role="status">{status}</p> : <>
      <div><button type="button" className={styles.main} onClick={() => folder.current?.click()}>フォルダーを選ぶ</button><button type="button" className={styles.button} onClick={() => files.current?.click()}>ファイルを選ぶ</button></div>
      <p>顕微鏡のファイルのままでよい。群と実験回は、フォルダーとファイルの名前から読む。ここにドロップしてもよい。</p><Analyses current={r.workspaceId}/></>}{report}</main>
      : <main className={styles.columns}>
        <Guard name="画像" mark={fields}><section className={`${styles.panel} ${styles.images}`} aria-label="画像" ref={panel}>
          {/* What can be done with the images that are chosen stands in the place of the stains, so that no image moves under the hand. */}
          <div className={styles.bar} data-choosing={selected.size > 0 || undefined}>
            {selected.size > 0 ? <><strong>{selected.size} 枚を選択</strong>{tools}<button type="button" className={styles.button} onClick={() => setSelected(new Set())}>選択をやめる</button></> : <Stains nuclear={stains.nuclear} others={stains.others} colour={own => colours.get(own) ?? "#fff"} seen={seen} onSee={look}
              onName={(own, text) => change(nameStain(experiment, own, text))} onNuclear={showNuclei}/>}
            {!selected.size && experiment.groups.length > 1 && <Menu label={control ? `対照：${control.label}` : "対照を選ぶ"} choices={[...experiment.groups.map(({id: own, label}) => ({key: own, label, chosen: own === control?.id, onChoose: () => change(madeBySame(experiment, setControl(experiment, own)))})),
              ...control ? [{key: "", label: "対照なし", onChoose: () => change(madeBySame(experiment, setControl(experiment, null)))}] : []]}/>}
            <p role="status">{status}</p>
          </div>
          {undecided && first && !coming && <div className={styles.ask}><p>核が写っている画像を選ぶと、測り始める</p><div>{undecided.channels.map(({id: own, label}) => <button type="button" key={own} onClick={() => soon(() => r.applySetup({nuclear: [{fieldId: undecided.fieldId, channel: own}], design: null}))}>
            <Thumbnail field={first.id} width={first.width} height={first.height} stains={[{id: own, color: "#ffffff"}]} size={168}/><span>{label}</span></button>)}</div></div>}
          {known && <PastedTableLine pasted={pasted} said={said} text={divides ?? ""} words={counts} nameOf={own => fields.find(({id: at}) => at === own)?.label ?? ""} onSelect={own => setSelected(new Set(own))} onChange={change} onHeight={setNoteHeight} reading={tableReading}/>}
          {pasting && <PasteAgain onPaste={pasted.paste} onClose={() => setPasting(false)}/>}
          {offer && <p className={styles.offer}><button type="button" className={styles.button} onClick={() => change(offer.take(experiment))}>{offer.text}</button></p>}
          {help.above}
          <div className={styles.all}>
          {/* Where they stand is known when the saved experiment is read; before that they would only jump. */}
          {known && <ImagesPanel experiment={experiment} fields={used} view={view} stains={shownStains} height={Math.max(260, height - (offer ? 128 : 84) - noteHeight - help.height)} opened={opened} selected={selected} onOpen={own => show(own)} onSelect={setSelected} onChange={change} beside={help.beside}/>}
          {report}
          {out.length > 0 && <details className={styles.out}><summary>外した画像 {out.length} 枚</summary><ul>{out.map(({id: own, label, width, height: tall}) => <li key={own}><Thumbnail field={own} width={width} height={tall} stains={shownStains} size={64}/><span title={label}>{label}</span>
            <button type="button" className={styles.button} onClick={() => leaveOut([own], false)}>戻す</button></li>)}</ul></details>}
          </div>
          {field && <OpenedImage field={field} result={result} stains={shownStains} place={placeOf(field.id)} positive={result ? positiveIn(field.id) : null} region={region} onRegion={setRegion} editable={adopted}
            at={at + 1} of={order.length} onStep={step => show(order[at + step] ?? field.id)} onClose={() => show(null)}
            onEdit={(operation, polygon, at, merged) => correct(field.id, revision => r.editMask(field.id, "nuclei", revision, operation, polygon, at, merged))}
            onDelete={async at => {await correct(field.id, revision => r.correct(field.id, "nuclei", revision, "delete", at));setRegion(null);}}>
            {unmeasured.some(({id: own}) => own === field.id) && <div className={styles.unmeasured}><p>{UNMEASURED}{field.error ? `。${field.error.split(" — ").at(-1)}` : ""}</p>
              <button type="button" className={styles.button} onClick={() => soon(async () => {if (field.exclusionReason) await r.excludeField(field.id, null);await r.detectNuclei([field.id]);})}>もう一度検出する</button></div>}
            {!selected.size && <div className={styles.tools}>{tools}</div>}
            {field.read && <ReadingMenu read={field.read} busy={coming} onRead={reading => void imports.read({field_id: field.id, scope: "form", reading})}/>}
          </OpenedImage>}
        </section></Guard>
        <Guard name="図" mark={live.answer}><FigurePanel height={Math.max(250, height - 230)} measured={measured.length} unmeasured={unmeasured.length} otherwise={otherwise.length} onKeep={shown => act(async () => {
          await r.keepExperiment(experiment);
          for (const {id: own, exclusionReason} of unmeasured) if (!exclusionReason) await r.excludeField(own, UNMEASURED);
          for (const own of otherwise) await r.excludeField(own, "ほかの画像と違う設定で検出した");
          const images = measured.filter(({id: own}) => !otherwise.includes(own)).map(({id: own}) => ({field: own, revision: results.get(own)!.revision}));
          return keepFigure(r.workspaceId!, shown, shownWith, images, await adapter.selectRevisions(r.workspaceId!, images));
        })} shift={limit} onShift={(shift, moving) => {if (!counted) return;setSlid({channel: counted, shift, moving});if (!moving) change(shiftLimit(experiment, counted, shift));}} note={axisNote(measured)} pairs={pairs} measures={measures} offered={offered} answers={answers} groups={groups} runs={runs} loose={grid.columns.length ? grid.loose.length : 0} waiting={r.loading ? 0 : done - asks} held={tableReading.holds(live.fresh)} by={tableReading.slot ? divides : null} counted={counts} asking={asks > 0 && !measured.length} pending={live.pending} error={live.error} selected={opened}
          imageName={own => fields.find(({id: at}) => at === own)?.label ?? ""} onImage={show} onMeasure={key => keep({...experiment, measure: key})} onAction={action => action === "two" ? change({...experiment, p_from: 2}) : action === "failed" ? show(unmeasured[0].id) : action === "again" ? soon(() => r.detectNuclei([...otherwise])) : action === "others" ? leave(imagesOf(lead!, lead!.without_other_settings!.units)) : setSelected(new Set(grid.loose.length ? grid.loose : used.map(({id: own}) => own)))}/></Guard>
      </main>}
  </div>;
}

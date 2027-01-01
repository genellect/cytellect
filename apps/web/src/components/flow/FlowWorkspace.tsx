"use client";
import {useRouter, useSearchParams} from "next/navigation";
import {Fragment, useEffect, useEffectEvent, useMemo, useRef, useState, useSyncExternalStore, type DragEvent} from "react";
import {ApiError} from "@/lib/api";
import {droppedFiles} from "@/lib/workspace/dropped-files";
import {brightness} from "@/lib/flow/brightness";
import {besideNames} from "@/lib/flow/by-table";
import {calledApart, inFolders, sourcesOf, whyCopied, type CalledImage} from "@/lib/flow/called";
import {offerOf} from "@/lib/flow/divisions";
import {columnKey, gridOf, ofImages, setControl, nameStain, shiftLimit, tidy, type Experiment, type ImagePlace} from "@/lib/flow/experiment";
import {allPairs, pairsOf, togglePair, withoutPairs} from "@/lib/flow/pairs";
import {createKeeper} from "@/lib/flow/keeper";
import {inOneTree, namesOf, readNames, type NamedImage} from "@/lib/flow/image-names";
import {axisNote, choiceOf, type HowRead, type ReadingChoice} from "@/lib/flow/image-reading";
import {placesLike, planWith} from "@/lib/flow/joined-images";
import {withImages} from "@/lib/flow/later-images";
import {undone} from "@/lib/flow/merge";
import {naturalOrder, runColour, type AxisGroup, type Live} from "@/lib/flow/figure";
import type {Point} from "@/lib/types";
import {measuresOf, nuclearIn, positiveChannel, stainsOf, type Selection} from "@/lib/flow/measures";
import {draftsOf} from "@/lib/flow/outline-drafts";
import {OTHERWISE, UNMEASURED, byResearcher} from "@/lib/flow/left-out";
import {createOutlineQueue} from "@/lib/flow/outline-queue";
import type {OutlineStep} from "@/lib/flow/outline-steps";
import {keepFigure} from "@/lib/flow/save-figure";
import {useActions} from "@/lib/flow/use-actions";
import {useFollowing, useLive, type LiveRequest} from "@/lib/flow/use-live";
import {useInView} from "@/lib/flow/use-in-view";
import {useMedia} from "@/lib/flow/use-media";
import {useMore} from "@/lib/flow/use-more";
import {useTable} from "@/lib/flow/use-table";
import {leftOut, type Line} from "@/lib/flow/words";
import {automaticSetup, rolesOf, takenAs, undecidedNuclei, type SetupField} from "@/lib/workspace/automatic-setup";
import {planOf} from "@/lib/workspace/import-plan";
import {underWay} from "@/lib/workspace/imports";
import {isPartial, regionCount} from "@/lib/workspace/result-regions";
import {loadReviewPreview, renameWorkspace, type ReviewData} from "@/lib/workspace/review-preview";
import {useColours} from "@/lib/workspace/use-colours";
import {useImports} from "@/lib/workspace/use-imports";
import {NEW_WORKSPACE, useWorkspaceRuntime, type ExperimentKept} from "@/lib/workspace/use-workspace-runtime";
import {ImportReport} from "@/components/workspace/imports/ImportReport";
import {Analyses} from "./Analyses";
import {HeldFigure} from "./HeldFigure";
import {Guard} from "./Guard";
import {ImageTools} from "./ImageTools";
import {ImagesPanel, standing, type ImageView} from "./ImagesPanel";
import {Menu} from "./Menu";
import {OpenedImage} from "./OpenedImage";
import {PastedTableLine} from "./PastedTable";
import {ReadingMenu} from "./ReadingMenu";
import {Stains} from "./Stains";
import {Thumbnail} from "./Thumbnail";
import {useUngrouped} from "./Ungrouped";
import styles from "./flow.module.css";

const NUCLEAR = "#3f86ff", COLOURS = ["#4fd36a", "#ff4fb3", "#ffc23d", "#3fd9e6"];
/** The images of this screen are loaded when they come into view (pictures.ts), not with the workspace, and a detection
 * that was under way goes on beside them. */
const WITHOUT_PICTURES = {followBeside: true, rereads: true, pictures: false, loadPreview: ((id, fields, options) => loadReviewPreview(id, fields, {...options, pictures: false})) as typeof loadReviewPreview};

/** The image that stands now where `own` stood: read in another way it is another one for the service. */
function successor(fields: ReadonlyArray<{field_id: string; replaces?: string[]}>, own: string): string {
  for (let next = fields.find(({replaces}) => replaces?.includes(own)); next; next = fields.find(({replaces}) => replaces?.includes(own))) own = next.field_id;
  return own;
}

/** The most measures that one answer holds (LiveComparisonRequest); of images with very many stains, the last have no small figure. */
const ASKED = 16;
/** The most pairs that one comparison holds (Contrasts, experiment_layout.py). */
const PAIRS = 100;
const NONE: ReadonlySet<number> = new Set(), NOTHING: readonly NamedImage[] = [];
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

/** Takes one thing back that the researcher did. False when nothing is left of it. */
type Step = () => void | false | Promise<unknown>;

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
/** The focus goes to a picture, or to the one where the Tab key stops, when what had it is gone. ``scroll``: it comes into view. */
const backTo = (image?: string, scroll = false) => requestAnimationFrame(() => {
  if (document.activeElement && document.activeElement !== document.body) return;
  const picture = image && document.querySelector<HTMLElement>(`[data-image="${CSS.escape(image)}"] [data-picture]`);
  (picture || document.querySelector<HTMLElement>("[data-picture][tabindex='0']"))?.focus({preventScroll: !scroll});
});
/** The images of the experiment, folder by folder, each called so that it is told apart from all others; those of them that are used and those
 * that were left out; the same lists until the workspace changes. ``plain``: the images as they came and as their files are called. */
const useImages = (data: ReviewData | null, names: ReadonlyMap<string, readonly string[]>) => useMemo(() => {
  const own = (data?.fields ?? []).filter(field => field.kind !== "reference"), byId = new Map(own.map(field => [field.id, field]));
  const plain: CalledImage[] = own.map(({id, label, acquiredOn: day}) => ({id, label, day, paths: names.get(id) ?? [label]})), tree = new Map(inOneTree(plain).map(image => [image.id, image.paths]));
  const laid = plain.map(image => ({...image, paths: tree.get(image.id)!})), called = calledApart(laid), fields = inFolders(laid).map(({id}) => ({...byId.get(id)!, label: called.get(id)!})), out = fields.filter(field => byResearcher(field.exclusionReason));
  return {fields, used: fields.filter(field => !out.includes(field)), out, plain, called};
}, [data, names]);

/** Images on the left, the figure on the right (docs/drafts/researcher-flow/plan.md §3). It opens at /workspace?view=flow
 * until it can do what the present screens do. */
export function FlowWorkspace() {
  const router = useRouter(), id = useSearchParams().get("id") || undefined, r = useWorkspaceRuntime(id, WITHOUT_PICTURES);
  // The experiment of the workspace that is open: what was saved, until the screen has it nothing is placed or saved anew.
  const [keeper] = useState(createKeeper), held = useSyncExternalStore(keeper.subscribe, keeper.getSnapshot, keeper.getSnapshot), known = !!r.workspaceId && held.workspace === r.workspaceId;
  const [movesSeen, setMovesSeen] = useState(0), [opened, setOpened] = useState<string | null>(null), [region, setRegion] = useState<number | null>(null), [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const near = useInView(r.showFields, opened);
  // The slider of the positive nuclei while it moves, and until the figure has what it says.
  const [slid, setSlid] = useState<{channel: string; shift: number; moving: boolean} | null>(null);
  const [looked, setLooked] = useState<ReadonlySet<string> | null>(null);
  const undo = useRef<Step[]>([]), [undos, setUndos] = useState(0);
  // Without a pointer that hovers there is no room for a tick on a small picture: while images are chosen, a tap chooses.
  const touch = useMedia("(hover:none)"), [picking, setPicking] = useState(false), choosing = touch && (picking || selected.size > 0), chosenBar = useRef<HTMLDivElement>(null), all = useMore<HTMLDivElement>();
  // The analysis that was deleted while it was open: its address is not taken again.
  const removed = useRef<string | undefined>(undefined);
  const [recalled, setRecalled] = useState<{id: string; title: string} | null>(null);
  const [outOpen, setOutOpen] = useState(false), outList = useRef<HTMLDetailsElement>(null);
  const files = useRef<HTMLInputElement>(null), folder = useRef<HTMLInputElement>(null), [panel, height] = useHeight<HTMLElement>();
  const {data, adapter} = r;
  // The files that each image was read from, with their folders: they tell its group and run.
  const names = useMemo(() => new Map<string, readonly string[]>([...(data ? adapter.selection()?.entries ?? [] : []).flatMap(entry => entry.field_id && entry.intake ? [[entry.field_id, entry.intake.names] as const] : []),
    ...(data?.fields ?? []).flatMap(({id: own, paths, read}) => paths ? [[own, namesOf(paths, read?.how.position)] as const] : [])]), [adapter, data]);
  const {fields, used, out, plain, called} = useImages(data, names), inUse = useRef(used);
  useEffect(() => {inUse.current = used;});
  // The detection of further images goes on beside what the researcher does; everything else is waited for.
  const {act: next, acting} = useActions(!r.loading && (!r.busy || r.detecting)), others = useRef(0);
  // The corrections of outlines are seen at once and saved behind it, those of every image; what is done with the results waits for them.
  const [outlines] = useState(() => createOutlineQueue()), correcting = useSyncExternalStore(outlines.subscribe, outlines.getSnapshot, outlines.getSnapshot);
  const act = <T,>(task: () => Promise<T>) => {others.current += 1;return outlines.idle().then(() => next(task)).finally(() => {others.current -= 1;});}, soon = (task: () => Promise<unknown>) => void act(task).catch(() => {/* The runtime says what went wrong. */});

  useEffect(() => {
    if ((id && id !== NEW_WORKSPACE) || !r.workspaceId || r.workspaceId === removed.current || r.busy) return;
    const url = new URL(window.location.href);
    url.searchParams.set("id", r.workspaceId);
    // Without the router's own state it takes the address over: else it would still open an empty analysis at the next chance.
    window.history.replaceState(null, "", url);
  }, [id, r.workspaceId, r.busy]);
  const open = useEffectEvent(() => {
    keeper.open(r.workspaceId, r.experiment(), r.specification().version);
    undo.current = [];setUndos(0);setMovesSeen(r.elsewhere);setOpened(null);setSelected(new Set());
    const drafts = r.workspaceId ? draftsOf(r.workspaceId) : null, left = drafts?.left() ?? [];
    outlines.clear();
    outlines.connect({keep: left => drafts?.keep(left)});
    // What was seen as done when the page was loaded again is saved now.
    outlines.resume(left);
  });
  useEffect(() => {if (!r.loading && r.workspaceId && !known) open();}, [r.loading, r.workspaceId, known]);
  // Every reading of the workspace may hold what was done in another window, and so may the moment when the researcher comes back to this one.
  const reread = useEffectEvent(() => {if (known) keeper.receive(r.experiment(), r.specification().version);}), come = useEffectEvent(() => {if (known && document.visibilityState === "visible") void r.lookAgain();});
  useEffect(() => reread(), [data]);
  useEffect(() => {
    const back = () => come();
    window.addEventListener("focus", back);document.addEventListener("visibilitychange", back);
    return () => {window.removeEventListener("focus", back);document.removeEventListener("visibilitychange", back);};
  }, []);
  const moves = r.elsewhere + held.moves;

  const remember = (step: Step) => {undo.current.push(step);setUndos(undo.current.length);};
  const forget = (step: Step) => {undo.current = undo.current.filter(own => own !== step);setUndos(undo.current.length);};
  // A press takes something back that can be seen: a step that has nothing left to take back is passed over.
  const back = () => {let step = undo.current.pop();while (step && step() === false) step = undo.current.pop();setUndos(undo.current.length);};
  const undoKey = useEffectEvent((event: globalThis.KeyboardEvent) => {
    if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === "z" && !(event.target as HTMLElement).closest?.("input, textarea, [contenteditable]")) {event.preventDefault();back();}
  });
  useEffect(() => {const key = (event: globalThis.KeyboardEvent) => undoKey(event);window.addEventListener("keydown", key);return () => window.removeEventListener("keydown", key);}, []);
  const imports = useImports(r, {plan: planOf}), {views, promised} = imports, saved = held.experiment, underWayNow = imports.under ?? imports.elsewhere;
  // Images that another window brings are prepared there.
  const theirs = new Set(imports.items.flatMap(item => item.theirs ? item.view?.fields.map(({field_id}) => field_id) ?? [] : []));
  const setupFields: SetupField[] = used.filter(({id: own}) => !theirs.has(own)).map(field => ({id: field.id, label: field.label, channels: field.channels, paths: [...names.get(field.id) ?? []], ...takenAs(field), nuclearChannelId: field.nuclearChannelId}));
  // What was asked of an import and refused is said with the others things that it has to say.
  const [refused, setRefused] = useState(""), asked = (task: Promise<unknown>) => task.then(() => setRefused(""), error => setRefused(error instanceof ApiError ? error.code : "import_failed"));
  /** Images that are read, and that this screen has not loaded yet. Until it has them they are still to come: what the
   * names of a part of the images tell is another experiment. */
  const arriving = useMemo(() => {
    const here = new Set(data?.fields.map(({id: own}) => own));
    return views.flatMap(view => view.fields).filter(({field_id}) => !here.has(field_id));
  }, [views, data]), coming = underWayNow !== null || arriving.length > 0;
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
  const images = useMemo((): NamedImage[] => [...plain, ...arriving.map(({field_id, path}) => ({id: field_id, paths: [path]})), ...promised.map(paths => ({id: `coming ${paths[0]}`, paths}))], [plain, arriving, promised]);
  const placed = useMemo(() => complete ? succeeded : withImages(images, succeeded), [complete, images, succeeded]);
  const experiment = known ? placed : saved, here = useMemo(() => new Set(fields.map(({id: own}) => own)), [fields]);
  /** Saves the experiment as it is then, on top of what the service holds then. */
  const save = () => {const own: ExperimentKept = {take: (theirs, version, images) => ofImages(keeper.take(theirs, version), images), kept: keeper.kept};return r.keepExperiment(own);};
  const keep = (next: Experiment) => {keeper.keep(next);void save();};
  const nowOf = (own: string) => successor(imports.getSnapshot().views.flatMap(view => view.fields), own);
  useEffect(() => {
    // Read in another way since, the image has other outlines: nothing is left of its corrections.
    outlines.connect({save: (own, plan, sent) => nowOf(own) !== own ? Promise.resolve({gone: true}) : next(() => r.saveOutlines(own, plan, sent))});
  });
  // The page may be closed while corrections wait: they go out at once, and the service uses them by itself. The browser asks only when some
  // of them would be lost, as without a connection.
  const sendAtOnce = useEffectEvent(() => outlines.leave((own, plan) => nowOf(own) === own ? r.sendOutlines(own, plan) : Promise.resolve(true), navigator.onLine)), unsavedOutlines = correcting.unsaved > 0;
  useEffect(() => {
    if (!unsavedOutlines) return;
    const hidden = () => {if (document.visibilityState === "hidden") sendAtOnce();}, closed = () => {sendAtOnce();}, before = (event: BeforeUnloadEvent) => {if (sendAtOnce()) event.preventDefault();};
    document.addEventListener("visibilitychange", hidden);window.addEventListener("pagehide", closed);window.addEventListener("beforeunload", before);
    return () => {document.removeEventListener("visibilitychange", hidden);window.removeEventListener("pagehide", closed);window.removeEventListener("beforeunload", before);};
  }, [unsavedOutlines]);
  /** An experiment of a while ago, with the images as they are called now; the very same one where none has changed (use-table.ts). */
  const asNow = (own: Experiment): Experiment => Object.keys(own.fields ?? {}).some(at => nowOf(at) !== at) ? {...own, fields: Object.fromEntries(Object.entries(own.fields!).map(([at, place]) => [nowOf(at), place]))} : own;
  /** A change by the researcher, which can be taken back. */
  const change = (next: Experiment) => {
    if (next === experiment) return;
    const before = experiment;
    // What came since, more images or a change elsewhere, stays when it is taken back.
    remember(() => keep(undone(keeper.getSnapshot().experiment, asNow(before), asNow(next))));
    setMovesSeen(moves);keep(next);
  };
  // Not on top of something that the researcher has done since this was drawn: that holds the places already.
  const place = useEffectEvent(() => {if (keeper.getSnapshot().experiment === saved) keep(experiment);}), unsaved = known && !r.loading && !coming && experiment !== saved;
  useEffect(() => {if (unsaved) place();}, [unsaved, saved]);
  // The researcher's own table divides the images that are here, whatever their names say; what the names say is saved before it.
  // ``tree``: the same images with their folders laid over each other, as their names are read.
  const {mine, tree} = useMemo(() => {const own = new Set(used.map(({id: at}) => at)), mine = images.filter(({id: at}) => own.has(at));return {mine, tree: inOneTree(mine)};}, [images, used]), pasted = useTable({experiment, images: mine, ready: known && !coming && !r.loading && !unsaved, change}), noted = pasted.waiting || pasted.nothing || pasted.choices.length > 0 || !!pasted.made;
  const namesToo = useMemo(() => pasted.made && besideNames(experiment, pasted.made, readNames(mine), mine.map(({id: own}) => own)), [pasted.made, experiment, mine]);

  // Which colour shows the nuclei is read from the names of the stains; then the nuclei are found, and the outlines are used as they are.
  const setup = r.loading ? null : automaticSetup(setupFields, null), unasked = undecidedNuclei(setupFields), undecided = unasked[0], nuclearSetup = setup?.stains.length ? JSON.stringify(setup.stains) : "";
  const tried = useRef("");
  const settle = useEffectEvent(() => {tried.current = nuclearSetup;void r.applySetup({stains: JSON.parse(nuclearSetup), design: null}).catch(() => {tried.current = "";});});
  const free = !r.busy && !r.loading && !acting && !r.error;
  // What was found is adopted first: the stains of images that came later would make it look as if it were found otherwise.
  const adoption = r.adoption("nuclei"), ready = !!adoption && adoption.state !== "running" && adoption.state !== "background";
  const take = useEffectEvent(() => {void r.acceptRun("nuclei").catch(() => {});});
  useEffect(() => {if (ready && free) take();}, [ready, free]);
  useEffect(() => {if (nuclearSetup && tried.current !== nuclearSetup && free && !ready) settle();}, [nuclearSetup, free, ready]);
  const waits = used.filter(field => !r.currentResult(field.id, "nuclei") && !r.shownCandidate(field.id, "nuclei") && !r.progressOf(field.id, "nuclei")).map(({id: own}) => own).filter(own => r.canDetectNuclei(own));
  const failed = (own: string) => !!r.progress[own]?.startsWith("失敗");
  const detect = useEffectEvent(() => {void r.detectNuclei(waits).catch(() => {});});
  const waiting = waits.join("\n");
  useEffect(() => {if (waiting && !nuclearSetup && free && !ready) detect();}, [waiting, nuclearSetup, free, ready]);

  const results = new Map(fields.map(field => [field.id, r.currentResult(field.id, "nuclei") ?? r.shownCandidate(field.id, "nuclei")]));
  // Which colour of one image is which of another: one answer for the figure, the pictures and what is offered.
  const stains = stainsOf(useColours(adapter.getColours, r.workspaceId, used), used, experiment.stains), measured = used.filter(field => results.get(field.id)), unmeasured = used.filter(field => !results.get(field.id) && (field.exclusionReason || failed(field.id)));
  // An image whose nuclei could not be found says so where it stands: a message about nothing else goes, and the others go on.
  const covered = !!r.error && r.error.split("\n").every(line => unmeasured.some(({id: own}) => line.startsWith(`${plain.find(({id: at}) => at === own)?.label}：`))), dismiss = useEffectEvent(() => r.dismissError());
  useEffect(() => {if (covered) dismiss();}, [covered]);
  const offered = measuresOf(stains, {sized: measured.length > 0 && measured.every(field => field.pixelSizeUm), shifts: experiment.shifts}), measure = offered.find(({key}) => key === experiment.measure) ?? offered[0];
  // Nothing is offered for a choice before the saved experiment is there: it would take the place of what was chosen.
  const measures = known && measure ? [measure, ...offered.filter(own => own !== measure)] : [];
  const request: LiveRequest | null = known && !r.loading && measured.length && measures.length ? {experiment: ofImages(experiment, here), images: measured.map(field => ({field_id: field.id, revision_id: results.get(field.id)!.revision})), left_out: out.map(({id: own}) => own), measures: measures.slice(0, ASKED).map(({selection}) => ({selection, method: "automatic", p_from: experiment.p_from ?? 3})), contrasts: null} : null;
  const toCome = used.length - measured.length - unmeasured.length, about = `${stains.nuclear?.id ?? ""} ${measure?.key ?? ""}`, live = useLive(r.workspaceId, request, toCome > 0, about);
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
  const shownStains = [...colours].filter(([own]) => seen.has(own)).map(([own, color]) => ({id: own, color, ids: [stains.nuclear, ...stains.others].find(stain => stain?.id === own)!.ids}));
  const stainsNow = useRef(stains);
  useEffect(() => {stainsNow.current = stains;});
  /** The nuclei are found in another colour; what was found and corrected in the one before stays with it. */
  const showNuclei = (chosen: string) => {
    const was = used.flatMap(field => {const channel = field.nuclearChannelId ?? field.channels.find(({role}) => role === "nuclear")?.id;return channel ? [{fieldId: field.id, channel}] : [];}), stain = stains.others.find(({id: own}) => own === chosen);
    if (!stain) return;
    let kept: Array<{field: string; revision: string}> = [];
    // Images that came since have the stain of before as well.
    if (was.length) remember(() => soon(() => {
      const before = [stainsNow.current.nuclear, ...stainsNow.current.others].find(own => own && was.some(({fieldId, channel}) => own.ids[nowOf(fieldId)] === channel));
      return r.showNuclei(before ? nuclearIn(inUse.current, before) : was, kept.filter(({field: own}) => nowOf(own) === own));
    }));
    setLooked(null);soon(() => {
      kept = used.flatMap(({id: own}) => {const result = r.currentResult(own, "nuclei");return result ? [{field: own, revision: result.revision}] : [];});
      return r.showNuclei(nuclearIn(used, stain));
    });
  };
  // What could divide the images that are used, beyond what their names have told already.
  const settled = known && !coming && !r.loading, offer = useMemo(() => settled ? offerOf(experiment, tree, readNames(tree)) : null, [settled, experiment, tree]);
  const grid = gridOf(experiment, used.map(({id: own}) => own)), sources = sourcesOf(grid.rows ?? [], tree), levels = new Map(experiment.second?.levels.map(({id: own, label}) => [own, label])), labels = new Map(experiment.groups.map(({id: own, label}) => [own, label]));
  const groups: AxisGroup[] = (live.answer?.groups ?? []).filter(({group_id, level_id}) => !group_id && !level_id || grid.columns.some(({key}) => key === columnKey(group_id, level_id)))
    .map(({condition, group_id, level_id}) => {const level = level_id ? levels.get(level_id) ?? null : null;return {condition, label: group_id ? labels.get(group_id) ?? condition : level ?? "全部の画像", level: group_id ? level : null};});
  const compared = live.answer?.groups ?? [], named = (condition: string) => compared.find(group => group.condition === condition)!;
  const pairs = lead && compared.length > 2 ? {chosen: !!experiment.contrasts, control: !!experiment.control_group_id, onBack: () => change(withoutPairs(experiment)),
    onToggle: (one: string, other: string) => change(togglePair(experiment, pairsOf(experiment, lead, compared), named(one), named(other), compared)),
    onAll: compared.length * (compared.length - 1) / 2 <= PAIRS ? () => change(allPairs(experiment, compared)) : null} : null;
  // What the figure on the screen does not hold, and the design that it was made of.
  const otherwise = live.answer?.measured_otherwise ?? [], shownWith = live.answer?.experiment_sha256 ?? "";
  // The runs that have a colour in the figure have it beside their images too. Before there is a figure they are in the order that it will have.
  const runs = lead?.runs?.length ? lead.runs : naturalOrder((experiment.units ?? []).map(({label}) => label)), calledInFigure = new Map(live.answer?.units?.map(({unit_id, unit}) => [unit_id, unit]));
  const colourOfRun = ({id: own, label}: {id: string; label: string}) => lead && !lead.runs?.length ? null : runColour(runs, calledInFigure.get(own) ?? label);
  const field = fields.find(({id: own}) => own === opened) ?? null, result = field ? results.get(field.id) : undefined;
  const help = useUngrouped({images: mine, open: known && !coming && grid.loose.length > 0, pasted, groupOf: own => labels.get(experiment.fields?.[own]?.group_id ?? "") ?? "", selected, onSelect: setSelected});
  const placeOf = (own: string) => {const at = experiment.fields?.[own];return [at?.level_id ? levels.get(at.level_id) : "", at?.group_id ? labels.get(at.group_id) : "群が不明", at?.unit_id ? experiment.units?.find(unit => unit.id === at.unit_id)?.label : ""].filter(Boolean).join(" ・ ");};
  const view = (own: string): ImageView => {const known = results.get(own);const drawn = known && outlines.shown(own, known), unread = known && isPartial(known) && !drawn?.length;return {outlines: unread ? undefined : drawn, positive: known ? positiveIn(own) : null, count: unread ? regionCount(known) : drawn ? new Set(drawn.map(({id: at}) => at)).size : null, state: known ? null : unmeasured.some(({id: at}) => at === own) ? "failed" : "wait"};};
  const targets = useMemo(() => selected.size ? [...selected] : opened ? [opened] : [], [selected, opened]);
  const leaveOut = (images: readonly string[], out: boolean) => soon(() => r.excludeFields(images, out ? "研究者が外した" : null).then(() => backTo(images[0])));
  const leave = (images: readonly string[], out = true) => {remember(() => leaveOut(images.map(nowOf), !out));leaveOut(images, out);};
  // The images that were left out, run by run: a run comes back in one step.
  const runOf = (own: string) => experiment.units?.find(({id: at}) => at === experiment.fields?.[own]?.unit_id)?.label ?? null, runsOut = [...new Set(out.map(({id: own}) => runOf(own)))].map(run => ({run, images: out.filter(({id: own}) => runOf(own) === run)}));
  const showOut = () => {setOutOpen(true);requestAnimationFrame(() => {const list = outList.current;list?.scrollIntoView({block: "nearest"});list?.querySelector("summary")?.focus({preventScroll: true});});};
  /** A correction of the outlines of an image: seen at once, saved behind it, and taken back like every other step. */
  const correct = async (own: string, operation: OutlineStep["operation"], ids: readonly number[], polygon: readonly Point[] = []) => {
    const known = r.currentResult(own, "nuclei"), shown = new Set(known && outlines.shown(own, known).map(({id: at}) => at));
    if (!known || isPartial(known) || ids.some(at => !shown.has(at))) throw new Error("この画像の輪郭は、いま作り直している");
    const key = crypto.randomUUID(), undo = () => outlines.undo(own, key, r.currentResult(own, "nuclei")?.revision);
    outlines.correct(own, known, {key, operation, ids, polygon});
    // After other steps that are taken back just now it is this one's turn when they are done.
    remember(() => {if (nowOf(own) !== own) return false;if (!others.current) return undo() && undefined;soon(async () => {undo();});});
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
      await asked(imports.arrange(from, before, planWith(plan, images, places)));
      // Taken apart again they are other images for the service: each gets the place back that its file had.
      const back = imports.getSnapshot().views.find(({id: at}) => at === from)?.fields ?? [];
      keep({...was, fields: Object.fromEntries([...others, ...back.flatMap(({field_id, path}) => held.has(path) ? [[field_id, held.get(path)!] as const] : [])])});
    });
    setSelected(new Set());void asked(imports.arrange(from, planWith(plan, images, places), before));
  };
  /** The images of one form are read in another way. Each is another image for the service then: taken back, the one that stands there is read as before. */
  const readAs = (own: string, how: HowRead, reading: ReadingChoice) => {
    const read = (choice: ReadingChoice, before: ReadingChoice) => asked(imports.read({field_id: nowOf(own), scope: "form", reading: choice}, before));
    remember(() => read(choiceOf(how), reading));void read(reading, choiceOf(how));
  };
  /** Pictures of an import that had been set aside are used, or no longer. */
  const takeAside = (own: string, pictures: string[], used: boolean) => {
    remember(() => asked(imports.use(own, pictures, !used)));void asked(imports.use(own, pictures, used));
  };
  /** The ticks end. What had the focus is gone with them: it goes back to the images, for those who go on with the keyboard. */
  const finish = (own: string | undefined = undefined) => {setSelected(new Set());setPicking(false);backTo(own);};
  /** The images that a line speaks of are chosen; what can be done with them stands above the images, and is brought into view. */
  const choose = (images: readonly string[]) => {
    setSelected(new Set(images));
    requestAnimationFrame(() => {const bar = chosenBar.current;if (!bar) return;const {top, bottom} = bar.getBoundingClientRect();if (top < 0 || bottom > window.innerHeight) bar.scrollIntoView({block: "start"});bar.focus({preventScroll: true});});
  };
  useEffect(() => brightness.use(new Set(used.map(({id: own}) => own))), [used]);
  const control = experiment.groups.find(({id: own}) => own === experiment.control_group_id);
  const adopted = !!field && !!r.currentResult(field.id, "nuclei");
  // What is done with the ticked images ends the ticks: the next ones are chosen anew.
  const tools = <ImageTools experiment={experiment} targets={targets} images={settled ? tree : NOTHING} joining={joining && {places: joining.places.length, onJoin: () => join(joining)}} onChange={next => {change(next);finish(targets[0]);}}
    onLeave={() => {leave(targets);finish();if (field && targets.includes(field.id)) setOpened(null);}}/>;
  /** Files that an earlier import still waits for go on there. Where other ones are chosen for an analysis that has no image yet, that import is over. */
  const add = (chosen: ArrayLike<File>, unopened: readonly string[] = []) => {
    const old = fields.length ? [] : imports.items.filter(({stage, view}) => stage === "waiting" && !view?.fields.length).map(({key}) => key);
    void asked(imports.add(chosen, () => {for (const item of imports.getSnapshot().items) if (old.includes(item.key) && item.stage === "waiting") void asked(imports.forget(item.key));}, unopened));
  };
  const drop = {onDragOver: (event: DragEvent) => {if (event.dataTransfer.types.includes("Files")) event.preventDefault();}, onDrop: (event: DragEvent) => {if (!event.dataTransfer.types.includes("Files")) return;event.preventDefault();void droppedFiles(event.dataTransfer).then(({files, unopened}) => add(files, unopened));}};
  useEffect(() => {folder.current?.setAttribute("webkitdirectory", "");}, []);
  const inputs = <>
    <input ref={files} type="file" multiple hidden onChange={event => {if (event.target.files) add(event.target.files);event.target.value = "";}}/>
    <input ref={folder} type="file" multiple hidden onChange={event => {if (event.target.files) add(event.target.files);event.target.value = "";}}/>
  </>;
  const show = (own: string | null, at: number | null = null) => {setOpened(own);setRegion(at);};
  const order = standing(grid), at = opened ? order.indexOf(opened) : -1;
  /** What stands beside a line of the figure is done with the images that the line speaks of. */
  const follow = ({action, images: own}: Line) => {
    if (action === "two") change({...experiment, p_from: 2});
    // One after the other: what helps is said where the image is open.
    else if (action === "failed") show(own[(own.indexOf(opened ?? "") + 1) % own.length]);
    else if (action === "again") soon(() => r.detectNuclei([...own]));
    else if (action === "others") leave(own);
    else choose(own);
  };
  // The open image stays open when it is read in another way.
  const standsNow = opened && !fields.some(({id: own}) => own === opened) ? successor(views.flatMap(view => view.fields), opened) : null;
  if (standsNow && fields.some(({id: own}) => own === standsNow)) setOpened(standsNow);
  // The name is the workspace's, not one of the experiment: it is kept here until the workspace is opened again.
  const title = recalled && recalled.id === r.workspaceId ? recalled.title : data?.title, callIt = (own: string, next: string) => {if (own === r.workspaceId) setRecalled({id: own, title: next});};
  const analyses = <Analyses current={r.workspaceId} onRemoved={() => {removed.current = r.workspaceId;router.push(`/workspace?view=flow&id=${NEW_WORKSPACE}`);}}
    onRenamed={(own, next, before) => {remember(() => renameWorkspace(own, before).then(() => callIt(own, before), () => {}));callIt(own, next);}}/>;
  // A picture that is there already is told by the name that the screen has for it.
  // Files that are none, such as notes in the folder, are named only when nothing else came of the choice.
  const told = {error: refused || imports.error, items: imports.items.map(item => item.view ? {...item, left: item.view.fields.length ? [] : item.left, view: {...item.view, without_picture: item.view.without_picture.filter(({why}) => why !== "not_an_image" || !item.view!.fields.length), aside: item.view.aside.map(picture => ({...picture, reason: whyCopied(picture, plain, called)}))}} : item)};
  const report = <ImportReport state={told} onComplete={(own, chosen) => void asked(imports.complete(own, chosen))} onResume={own => void asked(imports.resume(own))} onUse={takeAside} onForget={own => void asked(imports.forget(own))} chosenAbove={!fields.length}/>, done = toCome;
  // Images whose nuclear colour nobody knows wait for the researcher, not for the computer.
  const asks = unasked.reduce((sum, {fields: own}) => sum + own, 0), first = undecided && used.find(({id: own}) => own === undecided.fieldId);
  const status = r.loading ? "開いている" : coming ? underWay({under: underWayNow}) || "画像を読み取り中" : done > asks ? measured.length ? `核を探している：${measured.length} / ${used.length - asks - unmeasured.length} 枚` : "1 枚目の核を探している" : used.length && !done ? unmeasured.length ? `${measured.length} 枚を測定済み、${unmeasured.length} 枚は輪郭を検出できなかった` : `${used.length} 枚すべて測定済み` : "";
  return <div className={styles.screen} {...drop}>
    <header className={styles.header}><a href="/">cytellect</a>{title && <h1>{title}</h1>}
      {fields.length > 0 && <nav><button type="button" className={styles.button} disabled={!undos} onClick={back}>1 つ戻す</button>{analyses}<a className={styles.button} href={`/workspace?view=flow&id=${NEW_WORKSPACE}`}>新しい解析</a><button type="button" className={styles.button} onClick={() => files.current?.click()}>画像を追加</button><button type="button" className={styles.button} onClick={() => folder.current?.click()}>フォルダーを追加</button></nav>}</header>
    {inputs}
    {r.error && <p className={styles.error} role="alert">{r.error}<button type="button" className={styles.button} onClick={() => r.dismissError()}>閉じる</button></p>}
    {correcting.notes.length > 0 && <div className={styles.error} role="alert"><span>{correcting.notes.map(text => <span key={text}>{text}</span>)}</span><button type="button" className={styles.button} onClick={() => outlines.read()}>閉じる</button></div>}
    {correcting.offline && <p className={styles.moved} role="status">つながらないので、輪郭の修正 {correcting.unsaved} 件はまだ保存していない。つながると保存する</p>}
    {known && moves > movesSeen && <p className={styles.moved} role="status">別の画面で変わったので、読み直した{held.note === "over" ? "。両方で変えた所は、この画面の変更にした" : held.note === "lost" ? "。この画面の変更の一部は、元の画像か群がなくなったので、入っていない" : ""}
      <button type="button" className={styles.button} onClick={() => setMovesSeen(moves)}>閉じる</button></p>}
    {!fields.length ? <main className={styles.start}><h1>画像を入れると、図が出る</h1>{r.loading ? <p role="status">読み込み中</p> : status ? <p role="status">{status}</p> : <>
      <div><button type="button" className={styles.main} onClick={() => folder.current?.click()}>フォルダーを選ぶ</button><button type="button" className={styles.button} onClick={() => files.current?.click()}>ファイルを選ぶ</button></div>
      <p>顕微鏡のファイルのままでよい。群と実験回は、フォルダーとファイルの名前から読む。ここにドロップしてもよい。</p>{analyses}</>}{report}</main>
      : <main className={styles.columns}>
        <Guard name="画像" mark={fields}><section className={`${styles.panel} ${styles.images}`} aria-label="画像" ref={panel}>
          {/* What can be done with the images that are chosen stands in the place of the stains, so that no image moves under the hand. */}
          <div className={styles.bar} data-choosing={selected.size > 0 || choosing || undefined} ref={chosenBar} tabIndex={-1} role="group" aria-label={selected.size ? `選んだ画像 ${selected.size} 枚` : "画像の操作"}>
            {selected.size > 0 || choosing ? <><strong>{selected.size ? `${selected.size} 枚を選択` : "画像を押して選ぶ"}</strong>{selected.size > 0 && tools}<button type="button" className={styles.button} onClick={() => finish([...selected][0])}>選択をやめる</button></> : known && <Stains nuclear={stains.nuclear} others={stains.others} colour={own => colours.get(own) ?? "#fff"} seen={seen} onSee={look}
              onName={(own, text) => change(nameStain(experiment, own, text))} onNuclear={showNuclei}/>}
            {!selected.size && experiment.groups.length > 1 && <Menu label={control ? `対照：${control.label}` : "対照を選ぶ"} choices={[...experiment.groups.map(({id: own, label}) => ({key: own, label, chosen: own === control?.id, onChoose: () => change(setControl(experiment, own))})),
              ...control ? [{key: "", label: "対照なし", onChoose: () => change(setControl(experiment, null))}] : []]}/>}
            {touch && !choosing && <button type="button" className={styles.button} onClick={() => setPicking(true)}>画像を選ぶ</button>}
            <p role="status">{status}</p>
          </div>
          {undecided && first && !coming && <div className={styles.ask}><p>核が写っている画像を選ぶと、測り始める</p><div>{undecided.channels.map(({id: own, label}) => <button type="button" key={own} onClick={() => soon(() => r.applySetup({stains: [{fieldIds: undecided.fieldIds, assignments: rolesOf(undecided, own)}], design: null}))}>
            <Thumbnail field={first.id} width={first.width} height={first.height} stains={[{id: own, color: "#ffffff", ids: {[first.id]: own}}]} alone size={168}/><span>{label}</span></button>)}</div></div>}
          {known && <PastedTableLine pasted={pasted} images={mine.map(({id: own}) => own)} nameOf={own => fields.find(({id: at}) => at === own)?.label ?? ""} onSelect={own => setSelected(new Set(own))} names={namesToo && {...namesToo, take: () => change(namesToo.take())}}/>}
          {offer && <p className={styles.offer}><button type="button" className={styles.button} onClick={() => change(offer.take(experiment))}>{offer.text}</button></p>}
          {help.above}
          <div className={styles.all} ref={all}>
          {/* Where they stand is known when the saved experiment is read; before that they would only jump. */}
          {known && <ImagesPanel onNear={near} sources={sources} colourOf={colourOfRun} experiment={experiment} fields={used} view={view} stains={shownStains} height={Math.max(260, height - (offer ? 128 : 84) - (noted ? 56 : 0) - help.height)} opened={opened} selected={selected} choosing={choosing} onOpen={own => show(own)} onSelect={setSelected} onChange={change} beside={help.beside}/>}
          {report}
          {out.length > 0 && <details className={styles.out} ref={outList} open={outOpen} onToggle={event => setOutOpen(event.currentTarget.open)}><summary>外した画像 {out.length} 枚</summary>{runsOut.map(({run, images: own}) => <Fragment key={run ?? ""}>
            {own.length > 1 && <h2>{run ?? "実験回が不明"}<button type="button" className={styles.button} onClick={() => leave(own.map(({id: at}) => at), false)}>{own.length} 枚とも戻す</button></h2>}
            <ul>{own.map(({id: own, label, width, height: tall}) => <li key={own}><Thumbnail field={own} width={width} height={tall} stains={shownStains} size={64}/><span title={label}>{label}</span>
            <button type="button" className={styles.button} aria-label={`戻す：${label}`} onClick={() => leave([own], false)}>戻す</button></li>)}</ul></Fragment>)}</details>}
          </div>
          {field && <OpenedImage field={field} result={result} contours={result && !(isPartial(result) && !outlines.shown(field.id, result).length) ? outlines.shown(field.id, result) : undefined} mark={result && outlines.base(field.id, result)} stains={shownStains} place={placeOf(field.id)} positive={result ? positiveIn(field.id) : null} region={region} onRegion={setRegion} editable={adopted && !isPartial(result)}
            at={at + 1} of={order.length} onStep={step => show(order[at + step] ?? field.id)} onClose={() => {show(null);backTo(field.id, true);}}
            onEdit={(operation, polygon, at, merged) => correct(field.id, operation, operation === "add" ? [] : operation === "merge" ? merged ?? [] : [at!], operation === "merge" ? [] : polygon)}
            onDelete={at => {setRegion(null);return correct(field.id, "delete", [at]);}}>
            {unmeasured.some(({id: own}) => own === field.id) && <div className={styles.unmeasured}><p>{UNMEASURED}{field.error ? `。${field.error.split(" — ").at(-1)}` : ""}</p>
              <button type="button" className={styles.button} onClick={() => soon(async () => {if (field.exclusionReason) await r.excludeField(field.id, null);await r.detectNuclei([field.id]);})}>もう一度検出する</button></div>}
            {!selected.size && <div className={styles.tools}>{tools}</div>}
            {field.read && <ReadingMenu read={field.read} busy={coming} onRead={reading => readAs(field.id, field.read!.how, reading)}/>}
          </OpenedImage>}
        </section></Guard>
        <Guard name="図" mark={live.answer}><HeldFigure key={r.workspaceId ?? ""} answered={live.of === about} coming={!live.error && (!!request || done > asks)} nuclear={stains.nuclear} height={Math.max(250, height - 230)} measured={measured.length} onKeep={shown => act(async () => {
          await save();
          const failing = unmeasured.flatMap(({id: own, exclusionReason}) => exclusionReason ? [] : [own]);
          if (failing.length) await r.excludeFields(failing, UNMEASURED);
          if (otherwise.length) await r.excludeFields(otherwise, OTHERWISE);
          const images = measured.filter(({id: own}) => !otherwise.includes(own)).map(({id: own}) => ({field: own, revision: results.get(own)!.revision}));
          return keepFigure(r.workspaceId!, shown, shownWith, images, await adapter.selectRevisions(r.workspaceId!, images));
        })} shift={limit} onShift={(shift, moving) => {if (!counted) return;setSlid({channel: counted, shift, moving});if (!moving) change(shiftLimit(experiment, counted, shift));}} note={axisNote(measured)} pairs={pairs} measures={measures} offered={offered} answers={answers} groups={groups} runs={runs} missing={{loose: grid.columns.length ? grid.loose : [], runless: measured.map(({id: own}) => own).filter(own => !grid.loose.includes(own) && !experiment.fields?.[own]?.unit_id), unmeasured: unmeasured.map(({id: own}) => own), otherwise}} waiting={r.loading ? 0 : done - asks} asking={asks > 0 && !measured.length} pending={live.pending || !known || correcting.unsaved > 0} part={live.pending && live.part} out={out.length ? {text: leftOut(out.map(({id: own}) => own), used.map(({id: own}) => own), runOf, own => fields.find(({id: at}) => at === own)?.label ?? ""), onShow: showOut} : null} error={live.error} selected={opened}
          imageName={own => fields.find(({id: at}) => at === own)?.label ?? ""} onImage={show} onMeasure={key => change({...experiment, measure: key})} onAction={follow}/></Guard>
      </main>}
  </div>;
}

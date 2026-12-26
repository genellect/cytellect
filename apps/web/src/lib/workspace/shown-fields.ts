/**
 * The fields of the chosen files: what the names of each selection say (name-reading.ts), and what the researcher showed
 * about them in the list.
 *
 * Every selection is a round of its own. Its names are compared with each other and never with those of another round, so
 * no file chosen later, taken out or broken changes the fields of another selection. Files of two rounds are colours of
 * one field only when the researcher joins them.
 *
 * What is shown with a few files holds for the others that differ in the same way, and for no more:
 *  - inside one round for its files whose names have the same texts where the names shown differ;
 *  - between two rounds for these two, for the files whose names are the same but for those texts.
 * The channel of a name that says none follows the place it was shown in: an image that only the second folder has is
 * called like the others of that folder, never like those of the first.
 */
import {channelOf, compare, fieldKey, isCounted, naming, readNames, splitPath, tokensOf, unread, UNNAMED, wholeName, type Channel, type FileFacts, type Placement, type Stretch} from "./name-reading";

/** A file by the selection it came with and its name there. */
export interface Named {round: number; name: string}
/** What the researcher showed: these files are the colours of one field, or they are not. */
export interface Shown {kind: "join" | "split"; files: Named[]}
export interface ChosenFile extends Named {id: string; facts: FileFacts}
/** The field of a file, by an identity of its own (`place.key` is its name), and its colour there. */
export interface FieldPlace {field: string; round: number; place: Placement}

const natural = (a: string, b: string) => a.localeCompare(b, "en", {numeric: true});
const same = (a: Named, b: Named) => a.round === b.round && a.name === b.name;

/** How the files shown differ, and which other files differ in the same way. */
interface Rule {
  /** The files shown, in the order of their selections and texts: each plays a part that other files may play as well. */
  parts: Named[];
  /** The part that a file plays, and null for a file that differs in another way. */
  part: (file: Named) => number | null;
  /** What is left of a name without the texts in which the names shown differ: the same for the files of one field. */
  rest: (name: string) => string | null;
  /** The text that a part shows as its colour; empty where nothing but a number or the selection tells the parts apart. */
  text: (part: number) => {text: string; folder: boolean};
}
/** Null when the names shown cannot be compared: then what was shown holds for these files alone. */
function ruleOf(shown: readonly Named[], all: readonly Named[]): Rule | null {
  const names = [...new Set(shown.map(({name}) => name))];
  if (names.length === 1) {
    // The same name in several selections: the selection alone tells the colours apart.
    const parts = [...shown].sort((a, b) => a.round - b.round), at = new Map(parts.map(({round}, index) => [round, index]));
    return at.size < parts.length ? null : {parts, part: ({round}) => at.get(round) ?? null, rest: name => name, text: () => ({text: "", folder: false})};
  }
  const {sources, families, shared} = compare([...new Set([...all.map(({name}) => name), ...names])]), at = new Map(sources.map(({path}, index) => [path, index])), wanted = names.map(name => at.get(name)!);
  const family = families.find(({files}) => wanted.every(file => files.includes(file)));
  if (!family) return null;
  const index = new Map(family.files.map((file, index) => [sources[file].path, index])), members = names.map(name => index.get(name)!);
  const differ = family.stretches.filter(({marked}) => new Set(members.map(member => marked[member].text)).size > 1)
    .map((stretch): Stretch => ({...stretch, values: stretch.values.map((value, member) => ({...value, text: stretch.marked[member].text})), cuts: stretch.marked.map(({range}) => range)}));
  // A number that is another one in every name (a time, a running number) tells no colours apart. It may be left aside when
  // the rest of the names still tells every file from the others.
  const stamps = differ.filter(({marked}) => marked.every(({text}) => /^\D*\d+$/.test(text)) && new Set(marked.map(({text}) => text)).size === marked.length && marked.length > names.length), texts = differ.filter(stretch => !stamps.includes(stretch));
  if (!texts.length) return null;
  const cuts = (member: number) => differ.map(({level, cuts}) => ({level, range: cuts[member]})), said = (member: number) => texts.map(({marked}) => marked[member].text).join("\u0000");
  const rest = (name: string) => {const member = index.get(name);return member === undefined ? null : fieldKey(sources[family.files[member]], cuts(member), shared);};
  if (new Set(names.map(rest)).size > 1) return null;
  const parts = [...shown].sort((a, b) => a.round - b.round || natural(said(index.get(a.name)!), said(index.get(b.name)!))), key = ({round, name}: Named) => `${round}\u0000${said(index.get(name)!)}`, playing = new Map(parts.map((file, part) => [key(file), part]));
  if (playing.size < parts.length) return null;
  if (stamps.length) {
    const seen = new Set<string>();
    for (const file of all) if (index.has(file.name)) {const own = `${key(file)}\u0000${rest(file.name)}`;if (seen.has(own)) return null;seen.add(own);}
  }
  const name = naming(sources, family, texts, members);
  return {parts, rest, part: file => index.has(file.name) ? playing.get(key(file)) ?? null : null, text: part => {
    const {text, look} = name.at(index.get(parts[part].name)!), folder = name.level > 0;
    return {text: folder && look === "number" ? "" : text, folder};
  }};
}

/** The channel of each part. What a name says of its colour stays. A name that says nothing, or a count that the others have
 * as well (rc1-ch1, rc2-ch1), is called by the text in which it differs from them, or by its place among them (c1, c2). Two
 * parts that would be one channel are told apart by a number (`gfp-2`), so no image has to be given up. */
function channelsOf(parts: ReadonlyArray<{known: Placement; text: string; folder: boolean}>): Array<(own: Placement) => Channel> {
  const shared = (token: string) => parts.filter(({known}) => known.evidence !== "user" && known.token === token).length > 1;
  const said = parts.map(({known, text, folder}) => known.evidence !== "user" && !(text && isCounted(known) && shared(known.token)) ? channelIn(known) : text ? channelOf(text, folder ? "folder" : "filename") : null), taken = new Set(said.map(channel => channel?.token));
  let number = 0;
  const base = said.map(channel => {
    if (channel) return channel;
    do number++; while (taken.has(`c${number}`));
    return {...UNNAMED, token: `c${number}`};
  }), names = distinct(base);
  return base.map(({token}, part) => own => own.evidence === "user" || own.token === token || own.token === parts[part].known.token ? names[part] : channelIn(own));
}
const channelIn = ({token, label, stain, role, evidence}: Placement): Channel => ({token, ...(label === undefined ? {} : {label}), stain, role, evidence});
/** The channels of one field: one that has the identifier of another before it gets the next free number. */
function distinct(channels: readonly Channel[]): Channel[] {
  const taken = new Set(channels.map(({token}) => token)), used = new Set<string>();
  return channels.map(channel => {
    let number = 1, {token} = channel;
    while (used.has(token) || number > 1 && taken.has(token)) token = `${channel.token}-${++number}`;
    used.add(token);
    return number > 1 ? {...channel, token, label: `${channel.label ?? channel.stain ?? channel.token} ${number}`} : channel;
  });
}

/** The fields of the chosen files. `absent`: the names of files that are not to be added (they cannot be read, are copies,
 * were taken out or added already); they still tell how the others of their selection are named. */
export function fieldsOf(files: readonly ChosenFile[], absent: readonly Named[] = [], shown: readonly Shown[] = []): Map<string, FieldPlace> {
  const read = new Map<string, FieldPlace>();
  for (const round of new Set(files.map(file => file.round))) {
    const own = files.filter(file => file.round === round), places = readNames([...new Set(own.map(({name}) => name))], new Map(own.map(({name, facts}) => [name, facts])), absent.filter(file => file.round === round).map(({name}) => name));
    for (const {id, name} of own) {const place = places.get(name)!;read.set(id, {field: `${round}\u0000${place.key}`, round, place});}
  }
  // Merged pictures are no files of a field: they go where their field goes.
  const pictures = files.filter(({id}) => read.get(id)!.place.composite), images = files.filter(({id}) => !read.get(id)!.place.composite), result = new Map(images.map(({id}) => [id, read.get(id)!]));
  for (const [index, decision] of shown.entries()) (decision.kind === "join" ? join : split)(result, images, absent, decision, index);
  for (const {id, name, round} of pictures) {
    const {field, place} = read.get(id)!, partners = images.filter(other => read.get(other.id)!.field === field).map(other => result.get(other.id)!), [first] = partners;
    result.set(id, first && partners.every(other => other.field === first.field) ? {...first, place: {...place, key: first.place.key}} : {field: `own ${id}`, round, place: unread(name)});
  }
  return ownNames(result, files);
}
/** Two fields of one selection never have one name: registration knows a field by it. */
function ownNames(result: Map<string, FieldPlace>, files: readonly ChosenFile[]): Map<string, FieldPlace> {
  const holder = new Map<string, string>(), renamed = new Map<string, string>();
  for (const {id, name} of files) {
    const {field, round, place: {key}} = result.get(id)!, free = (text: string) => (holder.get(`${round}\u0000${text}`) ?? field) === field;
    if (renamed.has(field)) continue;
    const own = [key, wholeName(name), name.replaceAll("\\", "/")].find(free) ?? `${name} ${id}`;
    holder.set(`${round}\u0000${own}`, field);renamed.set(field, own);
  }
  for (const [id, held] of result) result.set(id, {...held, place: {...held.place, key: renamed.get(held.field)!}});
  return result;
}
/** What a decision is about: the files of its selections, the files shown that are still there, and their rule. */
function about(result: ReadonlyMap<string, FieldPlace>, images: readonly ChosenFile[], absent: readonly Named[], {files}: Shown) {
  const rounds = new Set(files.map(({round}) => round)), own = images.filter(({round}) => rounds.has(round)), rows = new Map<string, ChosenFile[]>();
  for (const file of images) {const {field} = result.get(file.id)!, row = rows.get(field);if (row) row.push(file);else rows.set(field, [file]);}
  return {rounds, own, rows, marked: own.filter(file => files.some(other => same(file, other))), rule: ruleOf(files, [...own, ...absent.filter(({round}) => rounds.has(round))])};
}
/** 「分ける」: the row shown comes apart, and so do the others of its selections whose files differ in the same way only. Each
 * file is then an image of its own, called as its name alone says. */
function split(result: Map<string, FieldPlace>, images: readonly ChosenFile[], absent: readonly Named[], shown: Shown, index: number) {
  const {rounds, rows, marked, rule} = about(result, images, absent, shown), own = new Set(marked.map(({id}) => result.get(id)!.field));
  const alike = (row: readonly ChosenFile[]) => !!rule && row.every(file => rounds.has(file.round) && rule.part(file) !== null && rule.rest(file.name) === rule.rest(row[0].name));
  for (const [field, row] of rows) if (own.has(field) || alike(row)) for (const {id, name, round} of row) result.set(id, {field: `${index} ${id}`, round, place: {...readNames([name]).get(name)!, key: wholeName(name)}});
}
/** 「1 つの視野にまとめる」: the rows shown are one field, and so are the others whose files differ in the same way. */
function join(result: Map<string, FieldPlace>, images: readonly ChosenFile[], absent: readonly Named[], shown: Shown, index: number) {
  const {own, rows, marked, rule} = about(result, images, absent, shown), parts = rule?.parts ?? shown.files, texts = rule ? [] : differences(parts.map(({name}) => name));
  const part = (file: Named) => {const at = rule ? rule.part(file) : parts.findIndex(other => same(other, file));return at === null || at < 0 ? null : at;};
  const channels = channelsOf(parts.map((file, at) => {
    const here = marked.find(other => same(other, file)), known = here ? result.get(here.id)!.place : readNames([file.name]).get(file.name)!;
    return {known, ...(rule ? rule.text(at) : {text: texts[at], folder: false})};
  }));
  const placed = (file: ChosenFile): Placement => {const {place} = result.get(file.id)!, at = part(file);return at === null ? place : {key: place.key, ...channels[at](place)};};
  const rowOf = (files: readonly ChosenFile[]) => [...new Set(files.map(({id}) => result.get(id)!.field))].flatMap(field => rows.get(field)!);
  const unite = (row: readonly ChosenFile[], places: readonly Placement[], key: string) => {
    const field = `${index} ${row[0].id}`, round = Math.min(...row.map(({id}) => result.get(id)!.round));
    row.forEach(({id}, at) => result.set(id, {field, round, place: {...places[at], key}}));
  };
  // The rows shown become one whatever their files are called: two of one channel are told apart by a number.
  const first = rowOf(marked);
  if (first.length) {
    const own = first.map(placed), names = distinct(own.map(channelIn)), places = own.map(({key}, at) => ({key, ...names[at]}));
    const keys = new Set(places.map(({key}) => key)), rest = rule?.rest(parts[0].name) ?? null;
    // A name of which nothing is left is that of its colours (DAPI-GFP).
    unite(first, places, keys.size === 1 ? places[0].key : rest === null ? places[0].key : rest || places.map(({stain, label, token}) => stain ?? label ?? token).slice(0, 4).join("-"));
  }
  if (!rule) return;
  const groups = new Map<string, ChosenFile[]>(), done = new Set(first), left = own.filter(file => !done.has(file) && (file.facts.colours ?? 1) < 2 && part(file) !== null);
  for (const file of left) {const rest = rule.rest(file.name)!, group = groups.get(rest);if (group) group.push(file);else groups.set(rest, [file]);}
  for (const [rest, group] of groups) {
    const several = new Set(group.map(part)).size, row = several > 1 && several === group.length && !group.some(file => done.has(file)) ? rowOf(group) : [], places = row.map(placed);
    // One file for each part, and no colour twice in their rows: else they stay as they are.
    if (row.length && new Set(places.map(({token}) => token)).size === row.length) {
      const keys = new Set(places.map(({key}) => key));
      unite(row, places, keys.size === 1 ? places[0].key : rest || places.map(({stain, label, token}) => stain ?? label ?? token).slice(0, 4).join("-"));
      for (const file of row) done.add(file);
    } else for (const file of group) if (!done.has(file)) result.set(file.id, {...result.get(file.id)!, place: placed(file)});
  }
}

/** What each of some names has where they differ, when no rule compares them (A01_DAPI beside foo). A number alone, and names
 * that differ only in their folders, say nothing. */
function differences(names: readonly string[]): string[] {
  const stems = names.map(name => splitPath(name).stem), own = stems.map(tokensOf), length = Math.min(...own.map(name => name.length)), equal = (at: (name: (typeof own)[number]) => (typeof own)[number][number] | undefined) => own.every(name => at(name)?.text === at(own[0])?.text);
  let start = 0, end = 0;
  while (start < length - 1 && equal(name => name[start])) start++;
  while (end < length - 1 - start && equal(name => name.at(-1 - end))) end++;
  // A number keeps the word that says what it counts (s1_c1, s2_c2).
  if (start && own.every(name => name[start].kind === "number") && own[0][start - 1].kind === "word") start--;
  return names.map((_, index) => {
    const left = own[index].slice(start, own[index].length - end).filter((token, at, all) => token.kind !== "between" || at > 0 && at < all.length - 1), text = left.length ? stems[index].slice(left[0].start, left.at(-1)!.end) : "";
    return new Set(stems).size < 2 || /^\d*$/.test(text) ? "" : text;
  });
}

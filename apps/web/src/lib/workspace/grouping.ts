/**
 * Field/channel grouping for added files (workspace redesign U02).
 *
 * An unknown stain is not a problem to resolve: the channel keeps the text of its name. The only decision a run can
 * need is which channel detects nuclei.
 *
 * Evidence comes only from OME channel names, file names and folder names. The names chosen together are compared with
 * each other (name-reading.ts): the part that changes while the rest stays the same is the colour when it looks like
 * one. File order never pairs files, `c1`/`c2`-style tokens never establish a stain, and folders never become
 * independent experimental units. Where the names do not decide it every file is a field of its own.
 */
import {stainOf, type ChannelRole} from "./channel-words";
import {channelOf, readNames, splitPath, type Placement} from "./name-reading";

export {stainOf, type ChannelRole} from "./channel-words";
export type {Placement} from "./name-reading";

export type Evidence = "ome" | "filename" | "folder" | "user" | "registered_source";

export interface AddedFile {
  /** Relative path inside the dropped folder, or the bare file name. */
  path: string;
  size: number;
  /** Content hash when already known; used only for duplicate detection. */
  sha256?: string;
  inputMode?: "native" | "display-rgb";
  /** OME channel name when the header provides one (one channel per file). */
  omeChannel?: string;
  /** Channel names of a multi-channel OME-TIFF, read by the import API. */
  omeChannels?: string[];
  /** The field and the colour that the names chosen together gave this file. Without it the names are read here. */
  place?: Placement;
  /** How many colours the file holds, where its header or its pixels tell: only one with several is a merged picture. */
  colours?: number | null;
}

export interface ChannelDefinition {
  token: string;
  /** The channel's name as the file name writes it, when the token differs from it (`Cy3`, `アクチン`). */
  label?: string;
  /** Actual stain name; null when the evidence does not establish it. */
  stain: string | null;
  role: ChannelRole | null;
  evidence: Evidence;
}

export interface GroupedField {
  key: string;
  files: Record<string, AddedFile>;
  candidates: { well?: string; date?: string; folder?: string };
}

export type GroupingIssue =
  | { kind: "channel_range_reference"; path: string; channels: string[] }
  | { kind: "duplicate_channel"; field: string; token: string; paths: string[] }
  | { kind: "duplicate_content"; paths: string[] }
  | { kind: "missing_channel"; field: string; token: string }
  | { kind: "channel_unidentified"; path: string }
  /** Multi-channel OME-TIFF whose channel names are read on import; kept, never dropped. */
  | { kind: "channels_pending"; path: string };

export interface Grouping {
  fields: GroupedField[];
  channels: ChannelDefinition[];
  issues: GroupingIssue[];
}

const WELL_TOKEN = /^[A-P]\d{1,2}$/;
const DATE_TOKEN = /^(20\d{2})-?(\d{2})-?(\d{2})$/;
const IMAGE_EXTENSION = /\.(?:ome\.tiff?|tiff?)$/i;

export function isSupportedImage(path: string): boolean {
  return IMAGE_EXTENSION.test(path);
}

function describe(token: string, evidence: Evidence, name?: string): ChannelDefinition {
  const known = stainOf(token) ?? (name ? stainOf(name) : null);
  return known
    ? { token, stain: known.stain, role: known.role, evidence }
    : { token, stain: null, role: null, evidence };
}

/** Group added files into fields and channels without inferring stains from indices. */
export function groupFiles(files: AddedFile[], mode: "automatic" | "single" = "automatic"): Grouping {
  const issues: GroupingIssue[] = [];
  const fields = new Map<string, GroupedField>();
  const channels = new Map<string, ChannelDefinition>();
  const occupied = new Map<string, string[]>();
  const place = (file: AddedFile, key: string, folder: string, keyTokens: string[], definition: ChannelDefinition) => {
    const { token } = definition;
    if (!channels.has(token)) channels.set(token, definition);
    const field = fields.get(key) ?? { key, files: {}, candidates: candidates(keyTokens, folder) };
    const slot = `${key}\u0000${token}`;
    occupied.set(slot, [...(occupied.get(slot) ?? []), file.path]);
    field.files[token] ??= file;
    fields.set(key, field);
  };
  const unread = files.filter((file) => !file.place && !file.omeChannel && !file.omeChannels?.length);
  const read = mode === "automatic" ? readNames(unread.map((file) => file.path), new Map(unread.map((file) => [file.path, { colours: file.colours }]))) : new Map<string, Placement>();
  const pictures: Array<{ file: AddedFile; key: string }> = [];
  for (const file of files) {
    const { folders, stem } = splitPath(file.path);
    if (file.omeChannels?.length || file.omeChannel) {
      const tokens = stem.split(/[-_ .]+/).filter(Boolean), folder = folders.join("/"), key = [folder, tokens.join("-")].filter(Boolean).join("/");
      // A multi-channel container is one field; its channels come from the OME header.
      (file.omeChannels?.length ? file.omeChannels : [file.omeChannel!]).forEach((name, index) => {
        const token = name.trim() ? name.trim().toLowerCase() : `c${index + 1}`;
        place(file, key, folder, tokens, describe(token, "ome", name));
      });
      continue;
    }
    const own = file.place ?? read.get(file.path);
    if (!own) {
      place(file, [...folders, stem].join("/"), folders.join("/"), [stem], { token: "c1", stain: null, role: null, evidence: "user" });
      continue;
    }
    // A picture of several colours together is not a colour of its field: the separate pictures are used, and it is
    // reported beside them. This never identifies a biological stain or decomposes RGB intensities.
    if (own.composite) { pictures.push({ file, key: own.key }); continue; }
    const { key, token, label, stain, role, evidence } = own, at = key.lastIndexOf("/"), name = key.slice(at + 1);
    place(file, key, at < 0 ? "" : key.slice(0, at), evidence === "user" ? [name] : name.split("-"), { token, ...(label ? { label } : {}), stain, role, evidence });
  }
  for (const { file, key } of pictures) {
    const field = fields.get(key);
    if (field) issues.push({ kind: "channel_range_reference", path: file.path, channels: Object.keys(field.files).sort() });
    else place(file, key, "", [key], channelOf("image", "user"));
  }
  const doubled = new Set<string>();
  for (const [slot, paths] of occupied) {
    if (paths.length > 1) {
      const [field, token] = slot.split("\u0000");
      issues.push({ kind: "duplicate_channel", field, token, paths });
      doubled.add(slot);
      // Two candidates for one slot stay unresolved; neither is used.
      delete fields.get(field)!.files[token];
    }
  }
  const byHash = new Map<string, string[]>();
  for (const file of files) {
    if (file.sha256) byHash.set(file.sha256, [...(byHash.get(file.sha256) ?? []), file.path]);
  }
  for (const paths of byHash.values()) if (paths.length > 1) issues.push({ kind: "duplicate_content", paths });
  const tokens = [...channels.keys()].sort();
  for (const field of fields.values()) {
    for (const token of tokens) {
      if (!field.files[token] && !doubled.has(`${field.key}\u0000${token}`)) issues.push({ kind: "missing_channel", field: field.key, token });
    }
  }
  return {
    fields: [...fields.values()].sort((a, b) => a.key.localeCompare(b.key, "en", { numeric: true })),
    channels: tokens.map((token) => channels.get(token)!),
    issues,
  };
}

function candidates(tokens: string[], folder: string): GroupedField["candidates"] {
  const result: GroupedField["candidates"] = {};
  const well = tokens.find((token) => WELL_TOKEN.test(token));
  if (well) result.well = well;
  for (const token of tokens) {
    const match = DATE_TOKEN.exec(token);
    if (match) result.date = `${match[1]}-${match[2]}-${match[3]}`;
  }
  if (folder) result.folder = folder;
  return result;
}

/**
 * The one channel decision a run may need: which channel detects nuclei.
 * Recorded as the user's statement; stains are not inferred from it.
 */
export function chooseNuclearChannel(grouping: Grouping, token: string): Grouping {
  if (!grouping.channels.some((channel) => channel.token === token)) throw new Error("channel_unknown");
  return {
    ...grouping,
    channels: grouping.channels.map((channel) => channel.token === token
      ? { ...channel, role: "nuclear" as const, evidence: "user" as const }
      : channel.role === "nuclear" ? { ...channel, role: "measure" as const, evidence: "user" as const } : channel),
  };
}

/** Optional display/stain name; an empty name returns the channel to unknown stain. */
export function nameChannel(grouping: Grouping, token: string, stain: string): Grouping {
  // Known stains are written one way (ncl → NCL), so recipes recognise them.
  const value = stainOf(stain)?.stain ?? stain.trim();
  return {
    ...grouping,
    channels: grouping.channels.map((channel) => channel.token === token
      ? { ...channel, stain: value || null, evidence: "user" as const } : channel),
  };
}

export function channelName(channel: ChannelDefinition): string {
  return channel.stain ?? channel.label ?? channel.token;
}

/** Restore the union: incomplete fields need not contain every channel. */
export function restoredChannels(fields: Array<{image_info: {channels: Array<{channel_id: string; label: string; stain: string | null}>}}>): ChannelDefinition[] {
  const known = new Map<string, {label: string; channel: ChannelDefinition}>();
  for (const field of fields) for (const spec of field.image_info.channels) {
    const previous = known.get(spec.channel_id);
    if (previous && (previous.label !== spec.label || previous.channel.stain !== spec.stain)) throw new Error("保存されたチャンネル情報が一致しません。");
    known.set(spec.channel_id, {label: spec.label, channel: {token: spec.channel_id, stain: spec.stain, role: null, evidence: "registered_source"}});
  }
  return [...known.values()].map(value => value.channel).sort((a, b) => a.token.localeCompare(b.token));
}

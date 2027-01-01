/**
 * Files dropped on the workspace, for the same import as the 画像 and フォルダー buttons. A dropped folder
 * is read recursively, and each of its files keeps its path inside the dropped folder, as the folder
 * button's `webkitRelativePath` does, so the groups and runs are read from the same folder names.
 */

/** The part of a drop that is read: the items (folders included) where the browser offers them, else the files. */
export interface DropSource {
  items?: ArrayLike<Pick<DataTransferItem, "kind" | "getAsFile"> & {webkitGetAsEntry?: () => FileSystemEntry | null}>;
  files: ArrayLike<File>;
}

/** Said of a drop that gave nothing to add. */
export const FOLDER_UNREADABLE = "フォルダーを読み込めません。もう一度入れてください。", NO_IMAGES = "画像が見つかりません。";

const relativePaths = new WeakMap<File, string>();
/** A file that this page makes itself, at a place in a folder, as if the folder had been chosen. Made again it is the same, also in its time:
 * an import that was cut off goes on with it. */
export function fileAt(path: string, content: BlobPart): File {
  const file = new File([content], path.slice(path.lastIndexOf("/") + 1), {lastModified: Date.UTC(2026, 0, 1)});
  relativePaths.set(file, path);
  return file;
}
/** The path of a file to add: inside a dropped or chosen folder, else its name. */
export const intakePath = (file: File) => relativePaths.get(file) ?? (file.webkitRelativePath || file.name);

/** What a drop holds. `unopened`: the paths of what the browser could not open, such as a file that is kept in the cloud only. */
export interface Dropped {files: File[]; unopened: string[]}
const joined = (all: readonly Dropped[]): Dropped => ({files: all.flatMap(({files}) => files), unopened: all.flatMap(({unopened}) => unopened)});
const pathOf = (entry: FileSystemEntry) => entry.fullPath.replace(/^\/+/, "");

/** The dropped files; the items are taken at once, because a drop's items are readable only while its event runs. */
export function droppedFiles(transfer: DropSource): Promise<Dropped> {
  const items = transfer.items ? Array.from(transfer.items).filter(item => item.kind === "file") : [];
  if (!items.length) return Promise.resolve({files: Array.from(transfer.files), unopened: []});
  const taken = items.map(item => ({entry: item.webkitGetAsEntry?.() ?? null, file: item.getAsFile()}));
  return Promise.all(taken.map(({entry, file}) => entry?.isDirectory ? folderFiles(entry as FileSystemDirectoryEntry)
    : {files: file ? [file] : [], unopened: !file && entry ? [pathOf(entry)] : []})).then(joined);
}

async function folderFiles(folder: FileSystemDirectoryEntry): Promise<Dropped> {
  const reader = folder.createReader(), entries: FileSystemEntry[] = [], unopened: string[] = [];
  // A folder's entries arrive in batches until an empty one. What cannot be opened keeps nothing else back.
  try {
    for (;;) {
      const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) break;
      entries.push(...batch);
    }
  } catch {unopened.push(pathOf(folder));}
  return joined([{files: [], unopened}, ...await Promise.all(entries.map(entry => entry.isDirectory ? folderFiles(entry as FileSystemDirectoryEntry)
    : entry.isFile ? new Promise<Dropped>(resolve => (entry as FileSystemFileEntry).file(file => {relativePaths.set(file, pathOf(entry)); resolve({files: [file], unopened: []});}, () => resolve({files: [], unopened: [pathOf(entry)]})))
    : {files: [], unopened: []}))]);
}

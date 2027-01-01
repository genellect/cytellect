/**
 * 「見本の画像で試す」: three sets of public images, for whoever has none at hand. A set is one ZIP of this site, fetched when it is chosen,
 * and goes on as a folder that the researcher has chosen. scripts/sample_images.py makes the sets and says how their windows were chosen.
 */
import {fileAt} from "./workspace/dropped-files";

export interface SampleSet {
  id: string; title: string; line: string;
  /** In the ZIP, and the name of the analysis. */ folder: string; sha256: string;
  /** Beside the images in the analysis. */ authors: string; licence: string; licencePage: string; source: string; page: string; /** What the three images of a group are. */ replicates: string;
}
const CC_BY = {licence: "CC BY 4.0", licencePage: "https://creativecommons.org/licenses/by/4.0/"}, CC0 = {licence: "CC0", licencePage: "https://creativecommons.org/publicdomain/zero/1.0/"};
export const SAMPLES: readonly SampleSet[] = [
  {id: "nucleoli", title: "核小体と、転写を止める薬", line: "U2OS 細胞、2 群・3 反復、6 枚", folder: "見本：核小体と ActD", sha256: "b6cbeba22c81e0c699b6899d1c08a0f3769db510e8d601a3bc2648d9da016187",
    authors: "Schmidt HB, Rohatgi R, Brandman O", ...CC_BY, source: "Zenodo 6643470", page: "https://zenodo.org/records/6643470",
    replicates: "Rep1〜3 は配布元の呼び方で、独立した実験かは書かれていません。"},
  {id: "fkhr", title: "FKHR の核への移動と、Wortmannin", line: "U2OS 細胞、2 群・3 ウェル、6 枚", folder: "見本：FKHR と Wortmannin", sha256: "cedbd48b3251a18cf8b4b16fe8334afefbd777a762a4ef7c1f39dda981dc6594",
    authors: "Ravkin I", licence: "CC BY 3.0", licencePage: "https://creativecommons.org/licenses/by/3.0/", source: "BBBC013", page: "https://bbbc.broadinstitute.org/BBBC013",
    replicates: "1 枚のプレートの 3 ウェルずつで、実験は 1 回です。"},
  {id: "edu", title: "増えている細胞（EdU）と、CDK4/6 阻害剤", line: "乳腺の上皮細胞、2 群・3 プレート、6 枚", folder: "見本：EdU と Palbociclib", sha256: "d4aa798b7939814ecd373e5dc55cbc2c4a65cbe9817bf10f93be5465fb47b8c6",
    authors: "Barr AR, Weston WA, Holt JA ほか", ...CC0, source: "S-BIAD1013", page: "https://www.ebi.ac.uk/biostudies/bioimages/studies/S-BIAD1013",
    replicates: "Rep1〜3 は別々のプレートです。独立した実験かは、配布元に書かれていません。"},
];
/** The set that images come from, by where they lay in it. */
export const sampleOf = (paths: Iterable<string>): SampleSet | undefined => {
  for (const path of paths) {const set = SAMPLES.find(({folder}) => path.startsWith(`${folder}/`)); if (set) return set;}
};

export const NOT_FETCHED = "見本の画像を取得できません。もう一度押してください。";
export const DAMAGED = "見本の画像が壊れています。ページを再読み込みして、もう一度押してください。";

/** The files of a ZIP that holds them as they are, without packing them again. */
export function unzipped(data: ArrayBuffer): File[] {
  const view = new DataView(data), files: File[] = [];
  const end = data.byteLength - 22; // The ZIPs have no comment, so their list ends with the file.
  if (end < 0 || view.getUint32(end, true) !== 0x06054b50) throw new Error(DAMAGED);
  for (let left = view.getUint16(end + 10, true), at = view.getUint32(end + 16, true); left; left--) {
    const [packed, size, name, extra, comment] = [[10, 2], [24, 4], [28, 2], [30, 2], [32, 2]].map(([place, bytes]) => bytes === 2 ? view.getUint16(at + place, true) : view.getUint32(at + place, true));
    const entry = view.getUint32(at + 42, true), from = entry + 30 + view.getUint16(entry + 26, true) + view.getUint16(entry + 28, true);
    if (packed) throw new Error(DAMAGED);
    files.push(fileAt(new TextDecoder().decode(new Uint8Array(data, at + 46, name)), data.slice(from, from + size)));
    at += 46 + name + extra + comment;
  }
  return files;
}

/** Fetches a set. What it throws says what to do. */
export async function sampleFiles({id, sha256}: SampleSet, signal?: AbortSignal): Promise<File[]> {
  let data: ArrayBuffer;
  try {
    // Asked anew: the browser may still hold one that came damaged.
    const answer = await fetch(`/samples/try/${id}.zip`, {signal, cache: "no-cache"});
    if (!answer.ok) throw new Error(`${answer.status}`);
    data = await answer.arrayBuffer();
  } catch {throw new Error(NOT_FETCHED);}
  const digest = [...new Uint8Array(await crypto.subtle.digest("SHA-256", data))].map(value => value.toString(16).padStart(2, "0")).join("");
  if (digest !== sha256) throw new Error(DAMAGED);
  return unzipped(data);
}

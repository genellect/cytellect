/** Names for the tests of the import plan, written as patterns. `{1|2}` stands for different fields, `<DAPI|GFP>` for the
 * colours of one field, `~001|002~` for its heights and `^t1|t2^`, with the number alone, for its times. A colour with a plus
 * in front (`<DAPI|GFP|+merge>`) is a picture that lays the others over each other. */
export interface ExpectedField {files: Array<{path: string; z?: number; t?: number}>; overlays: string[]}
/** Patterns, or lists of the files of one field each. */
export type Names = string | ReadonlyArray<string | readonly string[]>;

const OPEN = /\{([^{}]*)\}/, COLOUR = /<([^<>]*)>/, HEIGHT = /~([^~]*)~/, TIME = /\^([^^]*)\^/;
/** The texts that a mark stands for, each with the value it has there. The plus of a merged picture is no part of the name. */
function each(text: string, mark: RegExp): Array<{text: string; value: string | null}> {
  const found = mark.exec(text);
  return found ? found[1].split("|").map(value => ({text: text.slice(0, found.index) + value.replace(/^\+(?=.)/, mark === COLOUR ? "" : "+") + text.slice(found.index + found[0].length), value})) : [{text, value: null}];
}
const braces = (text: string): string[] => OPEN.test(text) ? each(text, OPEN).flatMap(({text}) => braces(text)) : [text];
export function fields(pattern: string): ExpectedField[] {
  return braces(pattern).map(own => {
    const files: ExpectedField["files"] = [], overlays: string[] = [];
    for (const colour of each(own, COLOUR)) for (const height of each(colour.text, HEIGHT)) for (const time of each(height.text, TIME)) {
      if (colour.value?.startsWith("+")) overlays.push(time.text);
      else files.push({path: time.text, ...(height.value === null ? {} : {z: Number(height.value)}), ...(time.value === null ? {} : {t: Number(time.value)})});
    }
    return {files, overlays};
  });
}
export const listed = (names: Names): ExpectedField[] => (typeof names === "string" ? [names] : names).flatMap(value => typeof value === "string" ? fields(value) : [{files: value.map(path => ({path})), overlays: []}]);
/** All names of some patterns. */
export const paths = (names: Names) => listed(names).flatMap(({files, overlays}) => [...files.map(({path}) => path), ...overlays]);

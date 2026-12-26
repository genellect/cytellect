/** Names for the tests of the reading, written as patterns: `{1|2}` stands for different fields and `<DAPI|GFP>` for the
 * colours of one field; a name without `<…>` is a field of its own. */
export type Names = string | string[] | string[][];
export function fields(pattern: string): string[][] {
  const each = (text: string, mark: RegExp): string[] => {
    const found = mark.exec(text);
    return found ? found[1].split("|").flatMap(value => each(text.slice(0, found.index) + value + text.slice(found.index + found[0].length), mark)) : [text];
  };
  return each(pattern, /\{([^{}]*)\}/).map(field => each(field, /<([^<>]*)>/));
}
export const listed = (names: Names): string[][] => (typeof names === "string" ? [names] : names).flatMap(value => typeof value === "string" ? fields(value) : [value]);
export const sorted = (value: Iterable<Iterable<string>>) => [...value].map(files => [...files].sort()).sort((a, b) => a.join() < b.join() ? -1 : 1);

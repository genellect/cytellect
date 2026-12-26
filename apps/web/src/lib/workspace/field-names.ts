/** Short display names of the fields of one workspace (#326 U09). Exported files of one experiment often share most of
 * their name (「40x_1.4_Rep2_ActD1_20211201_01_111.ome.tif」), so the part that tells them apart was cut off. Display only:
 * the full name stays in the control's title, and saved results, tables and exports keep the registered name. */
const EXTENSION = /(\.ome)?\.(tiff?|png|jpe?g|czi|nd2|lif|zarr)$/i;

/** Field id → the parts of its name that differ between the fields. A name without parts in common with the others is
 * kept whole, and so is every name when shortening would leave two fields with the same one. */
export function shortFieldNames(fields: ReadonlyArray<{id: string; label: string}>): Map<string, string> {
  const whole = new Map(fields.map(field => [field.id, field.label]));
  if (fields.length < 2) return whole;
  // Each part keeps the separator before it, so what is left reads as in the name (「View 2」, 「Rep2_ActD1」).
  const parts = fields.map(field => field.label.replace(EXTENSION, "").match(/[_\s]*[^_\s]+/g) ?? []);
  const text = (values: string[]) => values.join("").replace(/^[_\s]+/, "");
  const count = Math.min(...parts.map(value => value.length));
  // Asked once for each part, not for each field: the names of a thousand fields are shortened at every change of the list.
  const shared = Array.from({length: count}, (_, index) => {const first = text(parts[0].slice(index, index + 1));return parts.every(value => text(value.slice(index, index + 1)) === first);});
  let names: string[];
  if (parts.every(value => value.length === count)) names = parts.map(value => text(value.filter((_, index) => !shared[index])));
  else {
    // Names of different shapes: only what they all start and end with is left out.
    const last = (value: string[], index: number) => text(value.slice(value.length - 1 - index, value.length - index));
    let start = 0, end = 0;
    while (start < count - 1 && shared[start]) start++;
    while (end < count - 1 - start && parts.every(value => last(value, end) === last(parts[0], end))) end++;
    names = parts.map(value => text(value.slice(start, value.length - end)));
  }
  if (names.some(name => !name) || new Set(names).size !== names.length) return whole;
  // A bare number says little on its own (「1」, 「2」): it is named as a field.
  return new Map(fields.map((field, index) => [field.id, /^\d+$/.test(names[index]) ? `視野 ${names[index]}` : names[index]]));
}

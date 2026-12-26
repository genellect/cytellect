import type {ImportPlan} from "./imports";

type Planned = NonNullable<ImportPlan["fields"]>[number];
const pathsOf = ({files, overlays = []}: Planned) => [...files.map(({path}) => path), ...overlays ?? []];
/** All files that a plan names. */
export const namedBy = ({fields = []}: ImportPlan) => new Set(fields.flatMap(pathsOf));

/**
 * The plan of an import that is given more files: `fresh`, by their paths. What was said of the files before (`before`) stays, for read
 * together with the new ones their names can mean other things: WT_1-ch1 and WT_1-ch2 are no longer two colours once WT_3-c1 lies beside
 * them. A new file may complete one image that is there, as the colour that this one lacks. The others are arranged among
 * themselves, as all names say it `together`, else as their own do `alone`.
 */
export function laterPlan(before: ImportPlan, together: ImportPlan, alone: ImportPlan, fresh: ReadonlySet<string>): ImportPlan {
  let fields = [...before.fields ?? []];
  const arranged = new Set<string>(), all = [together, alone].flatMap(({fields: own = []}) => own), isNew = (path: string) => fresh.has(path);
  // Those of several files first: a file that is named alone only hands over its colour.
  for (const field of [...all.filter(own => pathsOf(own).length > 1), ...all.filter(own => pathsOf(own).length < 2)]) {
    const paths = pathsOf(field), old = paths.filter(path => !isNew(path));
    if (!paths.some(isNew) || paths.some(path => arranged.has(path))) continue;
    // Files that are there belong to one image already, or each is one of its own: no two of these become one.
    const there = fields.filter(own => pathsOf(own).some(path => old.includes(path))), [one] = there;
    if (there.length > 1 || (one ? pathsOf(one).some(path => !old.includes(path)) || old.some(path => !pathsOf(one).includes(path)) : old.length > 1)) continue;
    // A picture that lays its colours over each other changes nothing of the image.
    fields = [...fields.filter(own => own !== one), one && !field.files.some(({path}) => isNew(path)) ? {...one, overlays: field.overlays} : field];
    for (const path of paths) if (isNew(path)) arranged.add(path);
  }
  return {fields};
}

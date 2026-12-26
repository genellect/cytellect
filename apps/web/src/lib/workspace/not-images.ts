/**
 * Files that surely hold no picture and belong to none: documents, slides, tables, programs. A chosen folder may hold such files that
 * have nothing to do with the images, so they stay on the computer and are named in the list. Everything else is sent: whether a text,
 * a table of values (csv, txt, xml) or a file without an ending belongs to an image, only the service can tell, for microscopes save
 * such files beside their images. Two endings that look like these are left out on purpose: `db` is the format of a plate reader, and
 * every slide of a scanner has its `Slidedat.ini`.
 */
const ENDINGS = new Set(["doc docx docm dot dotx rtf odt pages pdf one", "ppt pptx pptm pps ppsx odp key", "xls xlsx xlsm xlsb xltx ods numbers", "pzf pzfx prism jnb opj opju sav spv jmp rdata rds",
  "msg eml enl ris bib", "lnk url webloc exe dll msi bat cmd ps1 dmg pkg", "py pyc r rmd ipynb m", "mp3 m4a"].join(" ").split(" "));
/** What a system puts into every folder by itself. */
const SYSTEM = /^(?:thumbs\.db|desktop\.ini|\.ds_store)$/i;

export function surelyNoImage(path: string): boolean {
  const name = path.split("/").at(-1)!, ending = /[^.]\.([^.]+)$/.exec(name)?.[1].toLowerCase();
  return SYSTEM.test(name) || ending !== undefined && ENDINGS.has(ending);
}

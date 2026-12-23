/** The part of an AI answer that says how the main figure is composed (DraftFigurePresentation). */
export interface FigurePresentationDraft {
  composition: "quantification" | "images-quantification";
  legend_terms: {cell_line?: string | null; treatment?: string | null; stains?: string | null} | null;
}

/** An answer's presentation over the one applied before (#347): its composition is the latest, and a legend term it
 * leaves out keeps what an earlier answer gave. An answer without a presentation changes nothing. */
export function mergedPresentation(earlier: unknown, next: FigurePresentationDraft | null | undefined): FigurePresentationDraft | null {
  const prior = (earlier ?? null) as FigurePresentationDraft | null;
  if (!next) return prior;
  if (!prior?.legend_terms) return next;
  const given = Object.fromEntries(Object.entries(next.legend_terms ?? {}).filter(([, value]) => !!value));
  return {...next, legend_terms: {...prior.legend_terms, ...given}};
}

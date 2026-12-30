/** The channels of an image as the analysis reads them, and the stains whose names say what they show. */

export type ChannelRole = "nuclear" | "measure";
export type Evidence = "ome" | "filename" | "folder" | "user" | "registered_source" | "automatic";
export interface ChannelDefinition {
  token: string;
  /** Actual stain name; null when the evidence does not establish it. */
  stain: string | null;
  role: ChannelRole | null;
  evidence: Evidence;
}

interface KnownStain { stain: string; role: ChannelRole }
const STAINS: Record<string, KnownStain> = {
  dapi: { stain: "DAPI", role: "nuclear" },
  hoechst: { stain: "Hoechst", role: "nuclear" },
  ヘキスト: { stain: "Hoechst", role: "nuclear" },
  draq: { stain: "DRAQ", role: "nuclear" },
  draq5: { stain: "DRAQ5", role: "nuclear" },
  draq7: { stain: "DRAQ7", role: "nuclear" },
  gfp: { stain: "GFP", role: "measure" },
  egfp: { stain: "EGFP", role: "measure" },
  ncl: { stain: "NCL", role: "measure" },
  nucleolin: { stain: "NCL", role: "measure" },
  fibrillarin: { stain: "Fibrillarin", role: "measure" },
  ubf: { stain: "UBF", role: "measure" },
  rfp: { stain: "RFP", role: "measure" },
  mcherry: { stain: "mCherry", role: "measure" },
};
/** A known stain, optionally followed by a dye or wavelength number (Hoechst33342, DAPI405). */
const STAIN_TOKEN = new RegExp(`^(${Object.keys(STAINS).sort((a, b) => b.length - a.length).join("|")})(\\d{0,5})$`, "i");

/** Known stain for a token, keeping a dye/wavelength number in the name. */
export function stainOf(token: string): KnownStain | null {
  const match = STAIN_TOKEN.exec(token.trim());
  if (!match) return null;
  const known = STAINS[match[1].toLowerCase()];
  return { stain: `${known.stain}${match[2]}`, role: known.role };
}

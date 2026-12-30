/**
 * The light of four dyes, for the sign-in screen: how strongly each shines at each wavelength, from none to its most.
 *
 * GFP and mCherry are measurements: the emission of purified EGFP and mCherry by Mastop, Bindels, Gadella and Goedhart
 * (2017), https://doi.org/10.5281/zenodo.580169, CC BY 4.0. Averaged over 7 nm (EGFP) and 11 nm (mCherry, up to 43 nm in its faint
 * end), taken every 4 nm and scaled to the highest value. DAPI and Cy5 are drawn: their peaks are where the dyes have them, their shapes are not
 * measured (docs/oss.md says why). Nothing is calculated from any of the four.
 */
const EGFP = [0.01, 0.018, 0.04, 0.083, 0.156, 0.271, 0.432, 0.63, 0.824, 0.965, 1.0, 0.921, 0.781, 0.643, 0.54, 0.475, 0.427, 0.388,
  0.358, 0.323, 0.286, 0.245, 0.204, 0.168, 0.139, 0.116, 0.099, 0.085, 0.074, 0.064, 0.055, 0.048, 0.041, 0.035, 0.03, 0.025, 0.021,
  0.018, 0.017, 0.014, 0.012, 0.01, 0.01, 0.009, 0.008, 0.007];
const MCHERRY = [0.004, 0.004, 0.005, 0.008, 0.015, 0.028, 0.05, 0.089, 0.154, 0.251, 0.371, 0.526, 0.675, 0.819, 0.924, 0.984, 1.0, 0.965,
  0.912, 0.842, 0.769, 0.699, 0.641, 0.596, 0.563, 0.528, 0.488, 0.45, 0.419, 0.395, 0.377, 0.353, 0.326, 0.293, 0.266, 0.24,
  0.216, 0.196, 0.18, 0.166, 0.149, 0.135, 0.125, 0.114, 0.104, 0.095, 0.087, 0.081, 0.075, 0.07, 0.065, 0.06, 0.055, 0.05,
  0.046, 0.043, 0.039];

/** The wavelengths across the screen, in nm. */
const FROM = 395, TO = 770;
type Points = [wavelength: number, value: number][];

/** Measured every 4 nm from `first` on; past the measurement the light fades out. */
const measured = (first: number, values: number[]): Points =>
  [[first - 14, 0], [first - 6, values[0] / 3], ...values.map((value, index): [number, number] => [first + 4 * index, value]),
    [first + 4 * values.length + 6, values.at(-1)! / 3], [first + 4 * values.length + 26, 0]];
/** Drawn: a bell with a steep side towards the blue and a long one towards the red, and a shoulder where the dye has one. */
function drawn(peak: number, blue: number, red: number, shoulder = 0, at = 0): Points {
  const bell = (l: number) => Math.exp(-(((l - peak) / (l < peak ? blue : red)) ** 2)) + shoulder * Math.exp(-(((l - at) / 24) ** 2));
  const points: Points = [];
  for (let l = peak - 4 * 24; l <= TO + 4; l += 4) points.push([l, bell(l)]);
  const most = Math.max(...points.map(([, value]) => value));
  return points.map(([l, value]) => [l, value / most]);
}

export const EMISSION_BOX = {width: 1440, height: 504};
/** Where a wavelength stands across the screen, in percent. */
export const across = (wavelength: number) => 100 * (wavelength - FROM) / (TO - FROM);
const x = (wavelength: number) => across(wavelength) * EMISSION_BOX.width / 100;
const y = (value: number) => EMISSION_BOX.height - value * 500;
/** A smooth line through the points (Catmull–Rom), closed along the bottom. */
function area(points: Points): string {
  const p = points.map(([l, value]) => [x(l), y(value)]), number = (value: number) => value.toFixed(1);
  let path = `M${number(p[0][0])} ${EMISSION_BOX.height}L${p[0].map(number).join(" ")}`;
  for (let i = 0; i < p.length - 1; i++) {
    const [a, b, c, d] = [p[i - 1] ?? p[i], p[i], p[i + 1], p[i + 2] ?? p[i + 1]];
    const low = (value: number) => Math.min(EMISSION_BOX.height, value);
    path += `C${[b[0] + (c[0] - a[0]) / 6, low(b[1] + (c[1] - a[1]) / 6), c[0] - (d[0] - b[0]) / 6, low(c[1] - (d[1] - b[1]) / 6), c[0], c[1]].map(number).join(" ")}`;
  }
  return `${path}L${number(p.at(-1)![0])} ${EMISSION_BOX.height}Z`;
}

/** `ink`: the colour of its name on white. */
const dye = (name: string, peak: number, color: string, ink: string, points: Points) => ({name, peak, color, ink, path: area(points)});
export const DYES = [
  dye("DAPI", 461, "#2f62f4", "#1c4fd6", drawn(461, 34, 62)),
  dye("GFP", 509, "#12a566", "#0b7547", measured(470, EGFP)),
  dye("mCherry", 610, "#f2622e", "#b03a0c", measured(548, MCHERRY)),
  dye("Cy5", 670, "#c0143c", "#a80f33", drawn(670, 17, 26, .28, 716)),
];

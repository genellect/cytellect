/** Why an image is not in the figure although nobody left it out: it has to be out of the set of results from which a figure is kept
 * (region_cohorts.py AUTOMATIC_REASONS). It is not what the researcher left out, on the screen and in the legend. */
export const UNMEASURED = "輪郭を検出できなかった", OTHERWISE = "ほかの画像と違う設定で検出した";
export const byResearcher = (reason: string | null | undefined): boolean => !!reason && reason !== UNMEASURED && reason !== OTHERWISE;

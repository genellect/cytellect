import {measureLabel, metricTarget, nucleusPositivity} from "./metric-catalog";
import type {ReviewTarget} from "./review-preview";

/** The measure the researcher asked for (#317 B6, GD-05, analysis spec `requested_metric` 1.0.0): set by an AI proposal
 * the researcher applied or ran, or by choosing a measure. The image screen shows it per nucleus. Display state only:
 * it is not the primary-measure declaration, and it changes no detection or measurement. */
export interface RequestedMetric {version?: "1.0.0"; metric: string; region_set_id: ReviewTarget; channel_id: string | null}

const NUCLEAR = ["solidity", "axis_ratio", "eccentricity", "circularity", "nucleus_count", "nucleus_density_per_mm2"];
const SUMMARIES = ["nucleolar_count", "nucleolar_area_fraction", "nucleolar_area_px", "nucleolar_area_um2", "nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_circularity"];

/** The request for a measure chosen on a subject, as the API accepts it (analysis_spec.RequestedMetric): the region set
 * its values come from, and the stain only where the measure reads one. Null for a measure no result can have that way
 * (a stain missing, another region) and for the positive count and fraction, which are not values of a nucleus. */
export function requestedMetric(metric: string, subject: ReviewTarget, channel: string | null): RequestedMetric | null {
  if (nucleusPositivity(metric)) return null;
  const region = metricTarget(metric, subject);
  if (NUCLEAR.includes(metric) && region !== "nuclei") return null;
  if ([...SUMMARIES, "log2_nucleoplasm_over_nucleolus"].includes(metric) && region !== "nucleoplasm") return null;
  const stainless = metric.startsWith("area_") || NUCLEAR.includes(metric) || SUMMARIES.includes(metric);
  if (!stainless && !channel) return null;
  return {version: "1.0.0", metric, region_set_id: region, channel_id: stainless ? null : channel};
}

/** Whether a request is a value of each nucleus that the nucleus table lists: the nucleus's area or a stain in it, or
 * the nucleoli of each nucleus (read from the nucleoplasm set). */
export function nucleusMeasure(request: RequestedMetric): boolean {
  return (request.region_set_id === "nuclei" && ["area_px", "area_um2", "mean", "integrated", "mean_corrected", "integrated_corrected"].includes(request.metric))
    || (request.region_set_id === "nucleoplasm" && SUMMARIES.includes(request.metric));
}

/** Whether a request is a value of the nucleoli of each nucleus (count, area, shape). Its rows are kept with the
 * nucleoplasm set, but what the researcher asked for and checks on the image are the nucleoli (#326 U19). */
export function nucleolarSummary(request: RequestedMetric | null | undefined): boolean {
  return !!request && request.region_set_id === "nucleoplasm" && SUMMARIES.includes(request.metric);
}

const PROPOSAL_METRICS: Record<string, string> = {area: "area_px", mean_raw: "mean", integral_raw: "integrated", mean_corrected: "mean_corrected",
  integral_corrected: "integrated_corrected", ncl_log2_nucleoplasm_over_nucleoli: "log2_nucleoplasm_over_nucleolus"};
const PROPOSAL_REGIONS: Record<string, ReviewTarget> = {nucleus: "nuclei", nucleoli: "nucleoli", nucleoplasm: "nucleoplasm", supplied: "cell"};

/** What an applied AI proposal asks to measure: its comparison's outcome, else its first measure (as the statistics
 * draft reads it), on the region the proposal names, else the region it analyses. */
export function proposalRequest(draft: {metrics: Array<{metric: string; channel: string | null; region?: string | null}>;
  statistics: {y?: {metric: string; channel: string | null; region?: string | null} | null}}, target: ReviewTarget): RequestedMetric | null {
  const chosen = draft.statistics.y ?? draft.metrics[0];
  if (!chosen) return null;
  const metric = PROPOSAL_METRICS[chosen.metric] ?? chosen.metric;
  return requestedMetric(metric, (chosen.region && PROPOSAL_REGIONS[chosen.region]) || target, chosen.channel);
}

/** A measure's name in the workspace, whether it was saved under the proposal's name or its own. */
export const canonicalRequest = (metric: string): string => PROPOSAL_METRICS[metric] ?? metric;

export function sameRequest(a: RequestedMetric | null | undefined, b: RequestedMetric | null | undefined): boolean {
  return (a ?? null) === (b ?? null) || (!!a && !!b && a.metric === b.metric && a.region_set_id === b.region_set_id && (a.channel_id ?? null) === (b.channel_id ?? null));
}

/** The request's name wherever it is shown: 「核小体面積割合」, 「核質の平均輝度（NPM1）」. */
export function requestLabel(request: RequestedMetric, stain: (channel: string) => string): string {
  return measureLabel(request.metric, request.region_set_id, request.channel_id ? stain(request.channel_id) : null);
}

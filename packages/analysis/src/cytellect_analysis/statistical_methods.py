"""Versioned prose from saved facts; never calculate or change scientific results."""
from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .import_words import methods_lines, summed
from .nuclear_features import SHAPE_METRICS, is_feature, reads_no_stain
from .nuclear_features import methods_lines as feature_methods_lines
from .one_colour import of_all, provenance_of
from .saturation import methods_lines as saturation_lines


class StatisticalMethodsTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")
    id: Literal["cytellect-statistical-methods"]
    version: Literal["1.0.0", "1.1.0"]


# 1.1.0 names generic region sets in English and states recorded manual mask edits.
# The 1.0.0 body is retained unchanged for its saved documents.
CURRENT_METHODS_TEMPLATE = StatisticalMethodsTemplate(id="cytellect-statistical-methods", version="1.1.0")
REGION_SETS_EN = {"nuclei": "nuclei", "nucleoli": "nucleoli", "nucleoplasm": "nucleoplasm",
                  "gfp_positive": "GFP-positive signal regions", "ncl_positive": "NCL-positive signal regions"}
REGION_SOURCES_EN = {"stardist_nuclear": "StarDist nuclear segmentation", "cellpose_cell": "Cellpose cell segmentation",
                     "fiji_positive_regions": "Fiji signal thresholding",
                     "fiji_nuclear_compartment": "Fiji nuclear-compartment detection",
                     "manual": "manual drawing", "imported": "an imported label image"}


def methods_metadata(template):
    """None is the internal historical dispatch; explicit saved null is invalid."""
    if template is None:
        return {}
    return {"methods_template": StatisticalMethodsTemplate.model_validate(template).model_dump(mode="json")}


def template_version(template):
    """The validated document version, or None for the historical dispatch."""
    return None if template is None else StatisticalMethodsTemplate.model_validate(template).version


def region_set_name(region_set):
    """English name of a generic region set; the recorded (possibly translated) label is not prose."""
    region_set_id, source = region_set["region_set_id"], region_set.get("source")
    if region_set_id == "cell":
        return "cells" if source == "cellpose_cell" else "cell ROIs"
    return REGION_SETS_EN.get(region_set_id, region_set_id)


def region_definition(region_set):
    source = region_set.get("source")
    return (f"{region_set_name(region_set)} (region set ID {region_set['region_set_id']}; regions from "
            f"{REGION_SOURCES_EN.get(source, source)}; the recorded label is retained in figure-data.json)")


def saved_methods_template(result):
    figure = result.get("figure", {})
    if not isinstance(figure, dict):
        raise ValueError("statistical_methods_template_invalid")
    if "methods_template" not in figure:
        return None
    if figure["methods_template"] is None:
        raise ValueError("statistical_methods_template_invalid")
    return StatisticalMethodsTemplate.model_validate(figure["methods_template"])


def _count(row, key):
    value = row[key]
    if type(value) is not int or value < 0:
        raise ValueError("statistical_methods_source_invalid")
    return str(value)


def _automatic_background(result, metric, fields, channel_id):
    """Describe saved protocol 4.0.0 facts; the constants must be the recorded algorithm's."""
    from .background_candidate import ALGORITHM, CONSTANTS, FAILURE_REASONS, PROTOCOL_VERSION

    with_extra = 0
    established = 0
    for field in fields:
        records = [entry["background"] for entry in field["channel_provenance"]]
        if not records or any(
                record.get("background_source") != "automatic_candidate" or record.get("confirmed") is not False
                or record.get("algorithm") != ALGORITHM or record.get("algorithm_version") != PROTOCOL_VERSION
                or record.get("constants") != CONSTANTS or record.get("status") not in ("established", "not_established")
                or (record["status"] == "not_established") != (record.get("reason") in FAILURE_REASONS)
                for record in records):
            raise ValueError("statistical_methods_source_invalid")
        extra = {record.get("additional_exclusion") for record in records}
        if len(extra) != 1 or not isinstance(next(iter(extra)), bool):
            raise ValueError("statistical_methods_source_invalid")
        with_extra += next(iter(extra))
        if channel_id is not None:
            selected = [entry["background"] for entry in field["channel_provenance"]
                        if entry["channel"]["channel_id"] == channel_id]
            established += selected[0]["status"] == "established"
    input_modes = {field.get("image_info", {}).get("input_mode", "native") for field in fields}
    display = input_modes == {"display-rgb"}
    if not display and input_modes != {"native"} and not reads_no_stain(metric):
        raise ValueError("statistical_methods_source_invalid")
    plane = ("display-RGB transform 1.0.0 plane, max(R,G,B) ignoring alpha," if display else
             "measured planes, which are the sum along Z for a stack," if any(summed(field.get("image_info")) for field in fields) else
             "unchanged original pixels" if input_modes == {"native"} else "recorded native or display-RGB measurement planes")
    policy = fields[0]["measurement"]["version"]
    lines = [f"Measurement protocol 4.0.0 (policy {policy}, automatic_background) recorded raw mean, median and pixel sum "
             f"of the {plane} at original resolution, as in raw protocol 3.0.0, plus corrections from an automatic "
             f"background candidate (algorithm {ALGORITHM} {PROTOCOL_VERSION}). The candidate was selected by the software; "
             "it is not a human-confirmed background ROI."]
    if display:
        lines.append("These intensities are display codes, not acquired raw fluorescence; acquisition LUTs, clipping "
                     "and gamma cannot be reversed.")
    if not metric.endswith("_corrected"):
        lines.append("The selected outcome does not use these automatic background corrections.")
        return lines
    c = CONSTANTS
    nuclei = "every nucleus of the pinned source nuclear revision, including excluded nuclei"
    lines.append(
        "Per field and channel, on that measurement plane: every labelled pixel of the measured region set"
        + (f" and {nuclei}," if with_extra == len(fields) else "")
        + f" was excluded together with all pixels within a Euclidean distance of {c['perinuclear_margin_px']} px; "
        f"remaining pixels strictly above median + {c['bright_k']:g} × {c['mad_scale']:g} × max(MAD, {c['bright_mad_floor']:g}) "
        f"of that channel were also excluded. Non-overlapping {c['tile_size_px']} × {c['tile_size_px']} px tiles from the "
        f"image origin (partial edge tiles dropped) with at least {c['min_unexcluded_fraction']:.0%} unexcluded pixels were eligible. "
        "One rejection pass, on unexcluded pixels, removed tiles whose median differed from the median of tile medians by more than "
        f"{c['tile_median_k']:g} × {c['mad_scale']:g} × MAD of the tile medians, or whose MAD exceeded the median tile MAD by more than "
        f"{c['tile_dispersion_k']:g} × {c['mad_scale']:g} × MAD of the tile MADs. At least {c['min_tiles']} retained tiles with "
        f"centres in at least {c['min_quadrants']} image quadrants were required; b is the median of the unexcluded pixels of "
        "the retained tiles.")
    if 0 < with_extra < len(fields):
        lines.append(f"In {with_extra} of {len(fields)} fields, {nuclei}, was also excluded before the margin was applied.")
    lines.append("b is one value per field and channel: an illumination gradient is not removed (the recorded "
                 "retained tile-median range shows its spread) and field-wide diffuse signal can contribute to b.")
    if channel_id is not None:
        lines.append(f"For the selected channel, the candidate was established in {established} of {len(fields)} fields.")
    lines.append("Where no candidate met these criteria, corrected values are missing with the recorded reason "
                 "(automatic_background_insufficient_tiles or automatic_background_insufficient_coverage); "
                 "raw values were retained and the field was not excluded.")
    return lines


def _raw_background(fields):
    """What is known of the background of raw values: nothing, or its level since policy 1.3.0."""
    from .background_level import ALGORITHM, PROTOCOL_VERSION

    found = {(entry.get("background") or {}).get("algorithm") == ALGORITHM for field in fields for entry in field["channel_provenance"]}
    return (f"The level of the background was recorded for every field and channel ({ALGORITHM} {PROTOCOL_VERSION}) and is not subtracted "
            "from these values." if found == {True} else "Background was not established; corrected intensities are missing.")


def _measurement(result, version="1.0.0"):
    source, metric, fields = result["source_kind"], result["metric"], result["source_fields"]
    if not fields:
        raise ValueError("statistical_methods_source_invalid")
    lines = [f"Selected outcome: {metric}; unit: {result['unit']}."]
    if source == "measured-numerical-assay":
        lines.append("Previously measured numerical values were described in their recorded units. "
                     "This step performed no image measurement or background correction.")
        return lines
    legacy = automatic = False
    if source == "region-2d":
        from .region_policy import MEASUREMENT_POLICY, MODE_BY_PROTOCOL

        modes: set[str] = set()
        for field in fields:
            protocol = field.get("measurement_protocol", "1.0.0")
            policy = field.get("measurement")
            if protocol in ("2.0.0", "3.0.0", "4.0.0"):
                policy = MEASUREMENT_POLICY.validate_python(policy)
                if policy.mode != MODE_BY_PROTOCOL[protocol]:
                    raise ValueError("statistical_methods_source_invalid")
                modes.add(policy.mode)
            elif protocol == "1.0.0" and policy is None:
                modes.add("intensity-and-area")
            else:
                raise ValueError("statistical_methods_source_invalid")
        if len(modes) != 1:
            raise ValueError("statistical_methods_source_invalid")
        labels = {field["region_set"]["label"] for field in fields}
        if len(labels) != 1:
            raise ValueError("statistical_methods_source_invalid")
        review_word = "saved" if result.get("source_review") == "automatic_unreviewed" else "saved reviewed"
        definition = next(iter(labels))
        if version != "1.0.0":
            definitions = {region_definition(field["region_set"]) for field in fields}
            if len(definitions) != 1:
                raise ValueError("statistical_methods_source_invalid")
            definition = next(iter(definitions))
        lines.append(f"Region definition: {definition}. {review_word.capitalize()} integer-labelled pixel unions "
                     "in original image coordinates defined the measured regions; an object ID does not establish a biological cell.")
        channel_id = result["spec"]["selection"].get("channel_id")
        if channel_id is not None:
            identities = list[dict]()
            for field in fields:
                read = provenance_of(field, channel_id)
                if read is None:
                    raise ValueError("statistical_methods_source_invalid")
                identities.append(read["channel"])
            named = of_all(identities)
            label, stain = named["label"], named.get("stain")
            own = Counter(field["measured_channel_id"] for field in fields if field.get("measured_channel_id"))
            if len(own) and sum(own.values()) == len(fields):  # asked for by its name
                channel_id = own.most_common(1)[0][0]
                del own[channel_id]
            others = "".join(f", in {count} image{'' if count == 1 else 's'} {cid}" for cid, count in sorted(own.items()))
            lines.append(f"Measured channel: {label}; stain: {stain or 'not recorded'}; recorded channel ID: {channel_id}{others}.")
        automatic = "automatic_background" in modes
        if automatic:
            lines.extend(_automatic_background(result, metric, fields, channel_id))
        if "raw_intensity" in modes:
            input_modes = {field.get("image_info", {}).get("input_mode", "native") for field in fields}
            if input_modes == {"display-rgb"}:
                lines.append("Raw-intensity protocol 3.0.0 used display-RGB transform 1.0.0: max(R,G,B), "
                             "ignoring alpha, at original resolution. Values are display codes, not acquired raw fluorescence. "
                             "Acquisition LUTs, clipping and gamma cannot be reversed. " + _raw_background(fields))
            elif len(input_modes) > 1 and not reads_no_stain(metric):
                raise ValueError("statistical_methods_source_invalid")
            else:
                lines.append("Raw-intensity protocol 3.0.0 measured "
                             + ("the sum along Z of the original pixels" if any(summed(field.get("image_info")) for field in fields) else "original pixels")
                             + ". " + _raw_background(fields))
        if "area_only" in modes:
            summary_geometry = (result["spec"]["selection"]["source"] in ("field-summary", "compartment-summary")
                                and metric in ("nucleus_count", "nucleus_density_per_mm2", "nucleolar_area_px",
                                               "nucleolar_area_um2", "nucleolar_eccentricity", "largest_nucleolus_fraction",
                                               "nucleolar_circularity"))
            if metric not in ("area_px", "area_um2", *SHAPE_METRICS) and not summary_geometry:
                raise ValueError("statistical_methods_source_invalid")
            lines.append("Area-only measurement used measurement protocol 2.0.0 and policy 1.0.0 (area_only). "
                         "Fluorescence intensity and signal-saturation fractions were not measured. "
                         "Background estimation and correction were not performed.")
    elif source == "legacy-image-measurements":
        recipes = {field.get("recipe", {}).get("id") for field in fields}
        if len(recipes) != 1 or not recipes <= {"ncl-native-2d", "ncl-legacy-rgb", "gfp-nuclear-2d"}:
            raise ValueError("statistical_methods_source_invalid")
        recipe = next(iter(recipes))
        legacy = recipe == "ncl-legacy-rgb"
        lines.append(f"Source recipe: {recipe}. Saved nuclear masks and any applicable compartment masks defined the measurements.")
        if legacy:
            lines.append("For RGB inputs, the compatibility importer used max(R,G,B). Measurements used the recorded resized grid; "
                         "these intensities are not newly calculated native-resolution measurements. "
                         "Background was the median outside all nuclei on that grid, or zero when no outside pixels existed. "
                         "Corrected negative pixels were clipped to zero before averaging or summing. "
                         "Recorded conversion, resampling and compatibility QC parameters are retained in figure-data.json.")
        else:
            lines.append("Native measurements used unchanged original pixels. The nuclear-stain channel role does not establish the dye identity.")
        if metric.startswith("ncl_"):
            lines.append(("Compatibility compartments distinguish the nucleus, the NCL high-intensity region union and the remaining pixels; "
                          "high intensity does not establish biological nucleolar identity. " if legacy else
                          "NCL compartments distinguish the nucleus, the union of nucleolar candidate regions and the remaining nucleoplasm. ")
                         + "A union mean weights pixels, not individual object means. "
                         "Where regions were defined using NCL, their boundaries may change with the NCL distribution; "
                         "interpretation requires independent review.")
    else:
        raise ValueError("statistical_methods_source_invalid")
    lines.extend(methods_lines([(field.get("image_info") or {}).get("reading") for field in fields]))
    if result["spec"]["selection"].get("source") == "compartment-summary":
        from .common_statistics_figures import compartment_methods_sentence

        lines.append(compartment_methods_sentence("The outcome", metric,
                                                  result["spec"]["selection"].get("version", "1.0.0")))
    elif result["spec"]["selection"].get("source") == "field-summary":
        from .common_statistics_figures import field_summary_methods_sentence

        lines.append(field_summary_methods_sentence("The outcome", metric))
    elif is_feature(metric):
        lines.extend(feature_methods_lines(fields, metric))
    elif "area_px" in metric or "area_um2" in metric:
        lines.append("Area is the number of original-coordinate mask pixels; calibrated area multiplies this count by "
                     "the recorded X and Y pixel sizes (or the square of the scalar pixel size in nuclear recipes). "
                     "Unknown calibration is missing, never zero. Repeated channel rows do not increase region counts.")
    elif metric == "ncl_legacy_release":
        lines.append("The compatibility outcome is log2[(whole-nucleus corrected mean + epsilon)/(high-region corrected mean + epsilon)], "
                     "with epsilon=max(1, 1.4826 × background NCL MAD) as recorded by that recipe.")
    elif "over_nucleoli" in metric:
        if not legacy:
            lines.append("Native compartment correction subtracts the median of the recorded user-confirmed background ROI.")
        lines.append("The outcome is the background-corrected nucleoplasmic mean divided by the nucleolar-union mean"
                     + (", followed by log2." if "log2" in metric else ".")
                     + " Both corrected compartment means must be positive; undefined ratios retain a missing-value reason.")
    elif metric.endswith("count"):
        lines.append("The outcome counts high-intensity candidate objects on the compatibility measurement grid within each nucleus."
                     if legacy else "The outcome counts the saved nucleolar candidate objects within each nucleus.")
    elif metric.endswith("fraction"):
        lines.append("The outcome is the high-intensity union area divided by the nucleus area on the compatibility measurement grid."
                     if legacy else "The outcome is the nucleolar-union area divided by the nucleus area.")
    else:
        operation = next((name for name in ("integrated", "median", "mean") if name in metric), None)
        if operation is None:
            raise ValueError("statistical_methods_source_invalid")
        corrected = metric.endswith("_corrected")
        values = "max(I − b, 0)" if legacy and corrected else ("I − b" if corrected else "I")
        operator = {"integrated": "sum", "median": "median", "mean": "arithmetic mean"}[operation]
        lines.append(f"Each region outcome is the {operator} of ({values}) over its measured pixels.")
        if corrected and automatic:
            lines.append("Here b is the median of the automatic background candidate pixels of that field and channel. "
                         "Corrected values remain signed and unclipped"
                         + ("; the corrected integral equals ΣI − |R|b, where |R| is the region pixel count."
                            if operation == "integrated" else "."))
        elif corrected and not legacy:
            lines.append("Here b is the median of the saved user-confirmed background ROI. Native negative corrected values remain signed.")
        if not corrected:
            lines.append("The selected raw outcome does not subtract background.")
        if operation == "integrated":
            lines.append("Integrated intensity is a pixel sum, not concentration.")
    return lines


def _gating(result):
    if result["source_kind"] != "legacy-image-measurements":
        return []
    records = result["selection"]["records"]
    methods = sorted({row["gfp_gate_method"] for row in records if row.get("gfp_gate_method")})
    lines = ["Saved GFP selection flags were retained; no new threshold was fitted for this description."]
    if methods:
        lines.append("Recorded GFP selection methods: " + ", ".join(methods) + ".")
    for key, label in (("gfp_gate_threshold", "lower threshold"), ("gfp_gate_maximum", "upper bound")):
        values = {row[key] for row in records if row.get(key) is not None}
        if len(values) == 1:
            lines.append(f"Recorded GFP {label}: {next(iter(values))}.")
        elif values:
            lines.append(f"The recorded GFP {label} varies by field; all actual values are retained in selection.csv.")
    if any("gfp_selection" in warning for warning in result["warnings"]):
        lines.append("Manual or data-derived GFP selection is exploratory and requires independent validation.")
    return lines


def readable_descriptive_methods(result, version="1.0.0"):
    from .gfp_selection import recorded_gate_lines
    from .mask_corrections import mask_correction_methods_lines

    counts, selection = result["counts"], result["selection"]
    names = {field["field_id"]: field.get("display_name") for field in result["source_fields"]}
    corrections = (mask_correction_methods_lines(
        result, lambda fid: f"{names[fid]} (field_id={fid})" if names.get(fid) else f"Field {fid}")
        if version != "1.0.0" else [])
    lines = ["# Cytellect descriptive Methods", "", "Generated from saved settings; review before publication.",
             f"Statistical Methods template: cytellect-statistical-methods {version}.",
             f"Descriptive protocol: {result['descriptive_version']}; source: {result['source_kind']}.",
             *(["Regions have not completed visual review. These automatic descriptive outputs do not certify segmentation quality."]
               if result.get("source_review") == "automatic_unreviewed" else []),
             *_measurement(result, version),
             "Only per-field descriptions were calculated: median and linearly interpolated quartiles "
             "at index (n−1)p in the ordered observations. No hypothesis test, regression, standard error or confidence interval was calculated.",
             f"Selected observations: {_count(counts, 'observations')}; fields with selected values: "
             f"{_count(counts, 'selected_fields')} of {_count(counts, 'input_fields')} registered fields. "
             "Independent experimental n was not assessed; region, field and sample labels do not establish independence.",
             f"Of {_count(selection, 'input_rows')} measured observation rows, {_count(selection, 'excluded')} were explicitly excluded, "
             f"{_count(selection, 'gate_unselected')} were unselected by the saved gate and "
             f"{_count(selection, 'missing_metric_selected')} otherwise selected outcomes were missing.",
             *corrections,
             f"Explicitly excluded failed fields: {_count(counts, 'excluded_failed_fields')}; their observation counts remain unknown. "
             "Missing values and empty fields were retained with reasons, not replaced with zero.",
             *_gating(result),
             *recorded_gate_lines(result["selection"]),
             *saturation_lines(result["selection"]),
             "No new normalization, image processing or selection was performed by this descriptive protocol.",
             "Complete observation values, field summaries and selection records are in plot-data.csv, field-summary.csv, "
             "selection.csv and figure-data.json; missingness.csv is included when missing outcomes exist. "
             "The source JSON retains field, mask, channel, recipe and applicable background/calibration provenance. "
             "Hashes in the accompanying source/manifest identify those files.",
             "Original acquisition details and biological suitability require researcher review; absent facts are not inferred.",
             "Warnings: " + "; ".join(result["warnings"]), ""]
    if result["spec"]["selection"]["source"] == "field-summary":
        lines.append("One point per field; no redundant within-field median is shown. "
                     "A successfully measured field without adopted nuclei has count zero; failed fields do not.")
    return "\n".join(lines)


def readable_comparison_methods(result, version="1.0.0"):
    design, family = result["spec"]["design"], result["spec"]["comparison_family"]
    paired = design["kind"] == "paired"
    expected = "paired t-test" if paired else "Welch t-test"
    comparisons = result["comparisons"]
    if (not comparisons or any(row["method"] != expected or row["alternative"] != "two-sided"
                               or row["confidence_level"] != .95 for row in comparisons)):
        raise ValueError("statistical_methods_source_invalid")
    lines = ["# Cytellect generic-region comparison Methods", "", "Generated from saved settings; review before publication.",
             f"Statistical Methods template: cytellect-statistical-methods {version}.",
             f"Region comparison protocol: {result['region_comparison_version']}; inference core: {result['inference_version']}.",
             *_measurement(result, version), f"Declared independent experimental unit: {design['unit_definition']}.",
             "Aggregation: median of region observations within each field, mean of fields within each sample, "
             "then mean of samples within each independent experimental unit. Each retained unit contributes one value per condition; "
             "unequal numbers of regions or fields do not weight independent units."]
    for row in result["counts"]:
        lines.append(f"Condition {row['condition']}: n={_count(row, 'experimental_units')} independent experimental units "
                     f"from {_count(row, 'input_units')} input units ({_count(row, 'explicitly_excluded_units')} explicitly excluded); "
                     f"{_count(row, 'samples')} selected samples, {_count(row, 'selected_fields')}/{_count(row, 'input_fields')} "
                     f"selected/input fields and {_count(row, 'observations')} selected region observations.")
    if paired:
        lines.append(f"Pairing basis: {design['pairing_basis']}. Two-sided paired t-tests used the recorded within-pair differences.")
        for row in comparisons:
            lines.append(f"{row['group_a']} minus {row['group_b']}: {_count(row, 'complete_pairs')} complete pairs. "
                         "The effect is the mean within-pair difference; its 95% CI uses the paired-difference standard error and t distribution.")
    else:
        lines.append("Independent groups were compared by two-sided Welch t-tests without an equal-variance assumption. "
                     "Effects are differences between independent-unit means in the declared A minus B direction. "
                     "Difference 95% CIs use the Welch standard error and Welch–Satterthwaite degrees of freedom.")
    lines.extend(saturation_lines(result["selection"]))
    lines.append("Displayed group-mean 95% CIs use the standard error across independent units and Student t with n−1 degrees of freedom. "
                 "Group-mean and contrast intervals are pointwise, not simultaneous or multiplicity-adjusted.")
    lines.append(f"Holm correction covered the complete declared family {family['family_id']}: "
                 + "; ".join(f"{a} minus {b}" for a, b in family["contrasts"]) + ".")
    lines.extend([
        f"Recorded acquisition comparison basis: {result['acquisition']['review']['basis']}; researcher-confirmed, not machine-verified. "
        "No normalization or batch adjustment was applied.",
        "Explicit exclusions and unavailable outcomes remain in the source, observation, unit and pair ledgers. "
        "Unresolved failures, unexcluded units without outcomes and incomplete pairs were not silently omitted. "
        "Missingness was not assumed random; excluded failed-field observation counts remain unknown.",
        "Full values, test results and audit records are retained in figure-data.json and the accompanying plot-data, source-fields, "
        "observations, field-summary, sample-summary, experimental-units, unit-ledger, comparisons and applicable pair/missingness CSVs. "
        "File hashes are recorded in the source JSON and export manifest.",
        f"Source revision: {result['revision_id']}; source fingerprint: {result['source_fingerprint']}.",
        "Original acquisition details and biological suitability require researcher review; absent facts are not inferred.",
        "Warnings: " + "; ".join(result["warnings"]), "",
    ])
    return "\n".join(lines)

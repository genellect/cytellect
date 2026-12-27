"""Per-nucleus nucleolar/nucleoplasmic summary from saved masks and original pixels.

Primary metric (White et al., Mol Cell 2019, doi:10.1016/j.molcel.2019.03.019):
the ratio of mean intensities in the nucleolar union and in the nucleoplasm of the
same parent nucleus, reported as log2(nucleoplasm / nucleolus) so that larger
values mean relocation towards the nucleoplasm. The nucleolar mean is computed
over union pixels, not as a mean of object means (requirement A05). Integrated
values and the nucleolar area fraction are reported alongside (Potapova et al.,
eLife 2023). No pseudocount is added: an undefined or non-positive value is
missing with a reason (requirement A07).
"""
from __future__ import annotations

import math

import numpy as np

from .field_bands import band_rows, let_go
from .masks import region_boxes, validate_labels
from .pixel_values import numbers

PROTOCOL = "compartment-summary/1.0.0"


def compartment_regions(nuclei: np.ndarray, nucleoli: np.ndarray, nucleoplasm: np.ndarray) -> list[tuple]:
    """The checked masks of every nucleus inside its own bounding box. One field's channels share them."""
    validate_labels(nuclei, nucleoli)
    if nucleoplasm.shape != nuclei.shape:
        raise ValueError("compartment_summary_shape_mismatch")
    for rows in band_rows(nuclei.shape):
        plasm = nucleoplasm[rows]
        if np.any((plasm > 0) & (nucleoli[rows] > 0)) or np.any((plasm > 0) & (plasm != nuclei[rows])):
            raise ValueError("compartment_summary_masks_inconsistent")
        let_go(nuclei, nucleoli, nucleoplasm)
    regions = []
    for parent, box in region_boxes(nuclei).items():
        nucleus = nuclei[box] == parent
        labels = nucleoli[box]
        union = nucleus & (labels > 0)
        count = int(len({int(value) for value in np.unique(labels[union]) if value}))
        # The nucleoplasm lies within its nucleus (checked above), so the box holds all of it.
        regions.append((parent, box, nucleus, union, nucleoplasm[box] == parent, count))
    return regions


def compartment_summary(nuclei: np.ndarray, nucleoli: np.ndarray, nucleoplasm: np.ndarray,
                        image: np.ndarray, background: float | None = None, *, regions: list[tuple] | None = None) -> dict:
    """``regions``: ``compartment_regions`` of the same three masks, when several channels of one field are summarised."""
    if image.shape != nuclei.shape:
        raise ValueError("compartment_summary_shape_mismatch")
    if regions is None:
        regions = compartment_regions(nuclei, nucleoli, nucleoplasm)
    corrected = background is not None
    rows = []
    # Each nucleus is read inside its bounding box: the same pixels in the same order, so the same sums, without reading
    # the whole field once per nucleus.
    for parent, box, nucleus, union, plasm, count in regions:
        values = image[box].astype(np.float64)
        held = np.isfinite(values)
        row = {"nucleus_id": parent, "nucleus_area_px": int(nucleus.sum()), "nucleolar_count": count,
               "nucleolar_area_px": int(union.sum()), "nucleoplasm_area_px": int(plasm.sum()),
               "nucleolar_area_fraction": float(union.sum() / nucleus.sum()) if nucleus.any() else None,
               "nucleolar_mean": None, "nucleoplasm_mean": None, "nucleolar_integrated": None,
               "nucleoplasm_integrated": None, "ratio_nucleoplasm_over_nucleolus": None,
               "log2_nucleoplasm_over_nucleolus": None, "integrated_ratio_nucleolus_over_nucleoplasm": None,
               "missing_reason": None, "background": background,
               "values": "background_corrected" if corrected else "raw"}
        if not union.any():
            row["missing_reason"] = "no_nucleolus"
        elif not plasm.any():
            row["missing_reason"] = "no_nucleoplasm"
        elif not (union & held).any() or not (plasm & held).any():
            row["missing_reason"] = "no_pixel_with_a_number"
        else:
            offset = float(background) if background is not None else 0.0
            nucleolar, outside = numbers(values[union]), numbers(values[plasm])
            nucleolar_mean = float(nucleolar.mean()) - offset
            plasm_mean = float(outside.mean()) - offset
            nucleolar_integrated = float(nucleolar.sum()) - offset * len(nucleolar)
            plasm_integrated = float(outside.sum()) - offset * len(outside)
            row.update({"nucleolar_mean": nucleolar_mean, "nucleoplasm_mean": plasm_mean,
                        "nucleolar_integrated": nucleolar_integrated, "nucleoplasm_integrated": plasm_integrated})
            if nucleolar_mean <= 0 or plasm_mean <= 0:
                row["missing_reason"] = "nonpositive_signal"
            else:
                ratio = plasm_mean / nucleolar_mean
                row["ratio_nucleoplasm_over_nucleolus"] = ratio
                row["log2_nucleoplasm_over_nucleolus"] = math.log2(ratio)
                if nucleolar_integrated > 0 and plasm_integrated > 0:
                    row["integrated_ratio_nucleolus_over_nucleoplasm"] = nucleolar_integrated / plasm_integrated
        rows.append(row)
    return {"protocol": PROTOCOL, "rows": rows,
            "references": ["white-2019", "potapova-2023"],
            "definition": "log2(mean nucleoplasm / mean nucleolar union) per parent nucleus; no pseudocount"}

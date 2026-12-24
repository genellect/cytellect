"""Raster labels are canonical; polygons are edit inputs/display derivatives."""
import numpy as np
from scipy import ndimage as ndi
from skimage import draw, filters, measure, morphology, segmentation

from .contracts import MaskEdit, Recipe


def polygon_mask(shape, polygon):
    p = np.asarray(polygon, dtype=float)
    if p.ndim != 2 or p.shape[1] != 2 or len(p) < 3 or not np.isfinite(p).all():
        raise ValueError("invalid_polygon")
    if (p < 0).any() or (p[:, 0] > shape[1]).any() or (p[:, 1] > shape[0]).any():
        raise ValueError("polygon_outside_image")
    if abs(np.dot(p[:, 0], np.roll(p[:, 1], 1)) - np.dot(p[:, 1], np.roll(p[:, 0], 1))) <= 1e-10:
        raise ValueError("degenerate_polygon")
    mask = draw.polygon2mask(shape, p[:, ::-1] - 0.5)
    if not mask.any():
        raise ValueError("empty_polygon")
    return mask

def validate_label_array(labels):
    if (not isinstance(labels, np.ndarray) or labels.ndim != 2 or not labels.size
            or labels.dtype.kind not in "iu" or (labels < 0).any()
            or int(labels.max()) > np.iinfo(np.uint32).max):
        raise ValueError("invalid_label_array")


def region_boxes(labels: np.ndarray) -> dict[int, tuple[slice, slice]]:
    """The bounding box of every nonzero label, in label order.

    ``labels[box] == label`` selects the same pixels in the same (row) order as ``labels == label``, so every value read
    through it is the same, without reading the whole field once per region.
    """
    # Saved labels can be large and sparse, so they are compacted for find_objects.
    inside = labels > 0
    present = np.unique(labels[inside])
    compact = np.zeros(labels.shape, np.int64)
    compact[inside] = np.searchsorted(present, labels[inside]) + 1
    return {int(label): box for label, box in zip(present, ndi.find_objects(compact), strict=True)}


def validate_labels(nuclei, nucleoli):
    validate_label_array(nuclei)
    validate_label_array(nucleoli)
    if nuclei.shape != nucleoli.shape or (nuclei < 0).any() or (nucleoli < 0).any():
        raise ValueError("invalid_label_shapes")
    # Every nucleolus label lies inside exactly one nonzero nucleus. One pass over the
    # (nucleolus, nucleus) pairs instead of one full-image scan per nucleolus.
    inside = nucleoli > 0
    if not inside.any():
        return
    pairs = np.unique(np.stack([nucleoli[inside].astype(np.int64), nuclei[inside].astype(np.int64)]), axis=1)
    if (np.unique(pairs[0], return_counts=True)[1] != 1).any() or (pairs[1] == 0).any():
        raise ValueError("nucleolus_requires_single_parent")

def detect_nucleoli(nuclei, ncl, dapi, recipe: Recipe):
    signal = ncl if recipe.nucleolar_method == "ncl-otsu" else dapi
    detection = filters.gaussian(signal, sigma=recipe.smoothing_sigma_px, preserve_range=True) if recipe.smoothing_sigma_px else signal.astype(float)
    labels = np.zeros_like(nuclei, dtype=np.uint32)
    states = {}
    next_id = 1
    for nucleus in np.unique(nuclei):
        if nucleus == 0:
            continue
        region = nuclei == nucleus
        values = detection[region]
        if np.ptp(values) <= 0:
            states[int(nucleus)] = "indeterminate"
            continue
        if recipe.nucleolar_method == "ncl-otsu":
            candidate = region & (detection > filters.threshold_otsu(values))
        else:
            candidate = region & (detection < np.percentile(values, recipe.dapi_low_percentile))
        candidate = morphology.remove_small_objects(candidate, min_size=recipe.minimum_area_px)
        if recipe.split_touching and candidate.any():
            distance = ndi.distance_transform_edt(candidate)
            maxima = morphology.local_maxima(distance) & candidate
            markers = measure.label(maxima)
            components = segmentation.watershed(-distance, markers, mask=candidate)
        else:
            components = measure.label(candidate, connectivity=2)
        for component in range(1, int(components.max()) + 1):
            if (components == component).sum() >= recipe.minimum_area_px:
                labels[components == component] = next_id
                next_id += 1
        states[int(nucleus)] = "candidate" if (labels[region] > 0).any() else "none"
    return labels, states

def contours(labels):
    result = []
    validate_label_array(labels)
    ids = np.unique(labels)
    if ids[0] != 0:
        ids = np.insert(ids, 0, 0)
    dense = np.searchsorted(ids, labels).astype(np.int32)
    for region in measure.regionprops(dense):
        y0, x0, y1, x1 = region.bbox
        local = np.pad(dense[y0:y1, x0:x1] == region.label, 1)
        for contour in measure.find_contours(local.astype(float), .5):
            points = [[float(x + x0 - .5), float(y + y0 - .5)] for y, x in contour]
            result.append({"id": int(ids[region.label]), "points": points})
    return result

def apply_label_edit(labels, operation, ids, polygon, *, allowed_mask=None):
    """Edit one original-coordinate plane without assigning biological meaning."""
    validate_label_array(labels)
    if len(set(ids)) != len(ids):
        raise ValueError("invalid_edit_labels")
    layer = labels.astype(np.uint32, copy=True)
    available = set(np.unique(layer)) - {0}
    if any(i not in available for i in ids):
        raise ValueError("unknown_label")
    if operation in ("add", "split") and int(layer.max()) == np.iinfo(np.uint32).max:
        raise ValueError("label_id_exhausted")
    if operation in ("add", "replace"):
        selected = polygon_mask(layer.shape, polygon)
        if operation == "replace" and len(ids) != 1:
            raise ValueError("replace_requires_one_label")
        target = ids[0] if operation == "replace" else int(layer.max()) + 1
        if (selected & (layer > 0) & (layer != target)).any():
            raise ValueError("overlap_requires_explicit_merge")
        if allowed_mask is not None:
            if (not isinstance(allowed_mask, np.ndarray) or allowed_mask.dtype != np.bool_
                    or allowed_mask.shape != layer.shape):
                raise ValueError("invalid_allowed_mask")
            if (selected & ~allowed_mask).any():
                raise ValueError("label_outside_allowed_mask")
        layer[layer == target] = 0
        layer[selected] = target
    elif operation == "delete":
        if not ids:
            raise ValueError("select_labels")
        layer[np.isin(layer, ids)] = 0
    elif operation == "merge":
        if len(ids) < 2:
            raise ValueError("merge_requires_multiple_labels")
        layer[np.isin(layer, ids)] = min(ids)
    elif operation == "split":
        if len(ids) != 1:
            raise ValueError("split_requires_one_label")
        selected = polygon_mask(layer.shape, polygon) & (layer == ids[0])
        if not selected.any() or np.array_equal(selected, layer == ids[0]):
            raise ValueError("split_requires_partial_region")
        layer[selected] = int(layer.max()) + 1
    else:
        raise ValueError("unsupported_label_operation")
    return layer


def apply_compartment_edit(labels, nuclei, compartment, operation, ids, polygon):
    """Edit nucleolar candidates inside exactly one saved parent nucleus.

    Nucleoplasm is derived (nucleus minus adopted nucleoli) and is never edited
    directly. A drawn or merged nucleolus may not span two nuclei or leave its
    parent; the parent comes from the saved nuclear labels, not from the drawing.
    """
    validate_label_array(nuclei)
    if nuclei.shape != labels.shape:
        raise ValueError("invalid_edit_labels")
    if compartment != "nucleoli":
        raise ValueError("nucleoplasm_is_derived")
    if operation in ("add", "replace"):
        selected = polygon_mask(labels.shape, polygon)
        parents = np.unique(nuclei[selected])
        parents = parents[parents > 0]
        if len(parents) != 1:
            raise ValueError("nucleolus_outside_parent")
        try:
            return apply_label_edit(labels, operation, ids, polygon, allowed_mask=nuclei == parents[0])
        except ValueError as exc:
            if str(exc) == "label_outside_allowed_mask":
                raise ValueError("nucleolus_outside_parent") from None
            raise
    if operation == "merge":
        layer = labels.astype(np.uint32, copy=False)
        parents = np.unique(nuclei[np.isin(layer, ids)])
        if len(parents[parents > 0]) > 1:
            raise ValueError("nucleoli_span_parents")
    return apply_label_edit(labels, operation, ids, polygon)


def apply_edit(nuclei, nucleoli, manual, edit: MaskEdit):
    validate_labels(nuclei, nucleoli)
    validate_label_array(manual)
    if manual.shape != nuclei.shape or len(set(edit.ids)) != len(edit.ids):
        raise ValueError("invalid_edit_labels")
    before = nuclei.copy()
    layers = {"nuclei": nuclei, "nucleoli": nucleoli, "manual": manual}
    allowed = None
    if edit.layer == "nucleoli" and edit.operation in ("add", "replace"):
        allowed = nuclei == edit.parent_id if edit.parent_id is not None else np.zeros(nuclei.shape, bool)
    try:
        changed_layer = apply_label_edit(layers[edit.layer], edit.operation, edit.ids, edit.polygon,
                                         allowed_mask=allowed)
    except ValueError as exc:
        if str(exc) == "label_outside_allowed_mask":
            raise ValueError("nucleolus_outside_parent") from None
        raise
    layers = {name: changed_layer if name == edit.layer else array.astype(np.uint32, copy=True)
              for name, array in layers.items()}
    nuclei, nucleoli, manual = (layers[name] for name in ("nuclei", "nucleoli", "manual"))
    if edit.layer == "nuclei":
        changed = before != nuclei
        affected = set(np.unique(before[changed])) | set(np.unique(nuclei[changed]))
        # Invalidate all child regions of touched parents, even outside changed pixels.
        invalid = np.isin(before, list(affected - {0})) | np.isin(nuclei, list(affected - {0}))
        nucleoli[invalid] = 0
    validate_labels(nuclei, nucleoli)
    return nuclei, nucleoli, manual

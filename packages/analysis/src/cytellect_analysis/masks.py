"""Raster labels are canonical; polygons are edit inputs/display derivatives."""
from collections.abc import Collection
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi
from skimage import draw, filters, measure, morphology, segmentation

from .contracts import MaskEdit, Recipe
from .field_bands import band_rows, in_bands, label_areas, let_go, scratch_plane

Window = tuple[slice, slice]


def polygon_window(shape, polygon) -> tuple[Window, np.ndarray]:
    """The pixels of a polygon, as the part of the image that they lie in and the mask of this part."""
    p = np.asarray(polygon, dtype=float)
    if p.ndim != 2 or p.shape[1] != 2 or len(p) < 3 or not np.isfinite(p).all():
        raise ValueError("invalid_polygon")
    if (p < 0).any() or (p[:, 0] > shape[1]).any() or (p[:, 1] > shape[0]).any():
        raise ValueError("polygon_outside_image")
    if abs(np.dot(p[:, 0], np.roll(p[:, 1], 1)) - np.dot(p[:, 1], np.roll(p[:, 0], 1))) <= 1e-10:
        raise ValueError("degenerate_polygon")
    if in_bands(shape) and in_bands(tuple(int(side) for side in np.ptp(p, axis=0))):
        return _large_window(shape, p)
    rows, columns = draw.polygon(p[:, 1] - 0.5, p[:, 0] - 0.5, shape)
    if not len(rows):
        raise ValueError("empty_polygon")
    window = (slice(int(rows.min()), int(rows.max()) + 1), slice(int(columns.min()), int(columns.max()) + 1))
    mask = np.zeros((window[0].stop - window[0].start, window[1].stop - window[1].start), dtype=bool)
    mask[rows - window[0].start, columns - window[1].start] = True
    return window, mask


def _large_window(shape, p: np.ndarray) -> tuple[Window, np.ndarray]:
    """The same for an outline around a large part of a field: ``draw.polygon`` gives two numbers for every pixel inside."""
    left, top = (int(side) for side in p.min(axis=0))
    right, bottom = (min(side, int(np.ceil(end)) + 1) for side, end in zip((shape[1], shape[0]), p.max(axis=0), strict=True))
    mask = np.zeros((bottom - top, right - left), dtype=bool)
    for rows in band_rows(mask.shape, 2 ** 22):
        inside = draw.polygon(p[:, 1] - 0.5 - top - rows.start, p[:, 0] - 0.5 - left, mask[rows].shape)
        mask[rows][inside] = True
    used = [np.flatnonzero(mask.any(axis=axis)) for axis in (1, 0)]
    if not len(used[0]):
        raise ValueError("empty_polygon")
    y, x = (slice(int(found[0]), int(found[-1]) + 1) for found in used)
    return (slice(top + y.start, top + y.stop), slice(left + x.start, left + x.stop)), mask[y, x]


def polygon_mask(shape, polygon):
    window, inside = polygon_window(shape, polygon)
    mask = np.zeros(shape, dtype=bool)
    mask[window] = inside
    return mask


def validate_label_array(labels):
    if (not isinstance(labels, np.ndarray) or labels.ndim != 2 or not labels.size
            or labels.dtype.kind not in "iu"):
        raise ValueError("invalid_label_array")
    for rows in band_rows(labels.shape):
        if int(labels[rows].min()) < 0 or int(labels[rows].max()) > np.iinfo(np.uint32).max:
            raise ValueError("invalid_label_array")
        let_go(labels)


def region_boxes(labels: np.ndarray, only: Collection[int] | None = None) -> dict[int, tuple[slice, slice]]:
    """The bounding box of every nonzero label, or of those of ``only``, in label order.

    ``labels[box] == label`` selects the same pixels in the same (row) order as ``labels == label``, so every value read
    through it is the same, without reading the whole field once per region.
    """
    boxes: dict[int, tuple[slice, slice]] = {}
    for rows in band_rows(labels.shape):
        # Saved labels can be large and sparse, so they are compacted for find_objects.
        band = labels[rows]
        inside = band > 0 if only is None else np.isin(band, list(only))
        top = left = 0
        if only is not None:  # a few regions: what follows looks at the part of the field that they lie in
            high, wide = (np.flatnonzero(inside.any(axis=axis)) for axis in (1, 0))
            if not len(high):
                continue
            top, left = int(high[0]), int(wide[0])
            band, inside = (part[top:high[-1] + 1, left:wide[-1] + 1] for part in (band, inside))
        present = np.unique(band[inside])
        compact = np.zeros(band.shape, np.int64)
        compact[inside] = np.searchsorted(present, band[inside]) + 1
        for label, (ys, xs) in zip(present.tolist(), ndi.find_objects(compact), strict=True):
            ys, xs = slice(ys.start + top + rows.start, ys.stop + top + rows.start), slice(xs.start + left, xs.stop + left)
            if label in boxes:  # begun in an earlier band
                above, beside = boxes[label]
                ys, xs = slice(above.start, ys.stop), slice(min(beside.start, xs.start), max(beside.stop, xs.stop))
            boxes[label] = (ys, xs)
        let_go(labels)
    return dict(sorted(boxes.items()))


def validate_labels(nuclei, nucleoli):
    validate_label_array(nuclei)
    validate_label_array(nucleoli)
    if nuclei.shape != nucleoli.shape:
        raise ValueError("invalid_label_shapes")
    # Every nucleolus label lies inside exactly one nonzero nucleus.
    if any(len(parents) != 1 or 0 in parents for parents in label_pairs(nucleoli, nuclei).values()):
        raise ValueError("nucleolus_requires_single_parent")


def label_pairs(labels: np.ndarray, under: np.ndarray) -> dict[int, dict[int, int]]:
    """For every nonzero label the values of ``under`` at its pixels, and how many pixels have each. One pass over the pairs
    instead of one full-image scan per label."""
    pairs: dict[int, dict[int, int]] = {}
    for rows in band_rows(labels.shape):
        inside = labels[rows] > 0
        found, counts = np.unique(np.stack([labels[rows][inside].astype(np.int64), under[rows][inside].astype(np.int64)]),
                                  axis=1, return_counts=True)
        for label, below, count in zip(*found.tolist(), counts.tolist(), strict=True):
            own = pairs.setdefault(label, {})
            own[below] = own.get(below, 0) + count
        let_go(labels, under)
    return dict(sorted(pairs.items()))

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

def contours(labels, every: int = 1, only: Collection[int] | None = None):
    """The outline of every region, or of those of ``only``. Of its corners, about one for each pixel along the line, every second,
    third ... can be kept, but not fewer than eight: the outline then stays within half as many pixels."""
    result = []
    validate_label_array(labels)
    for label, box in region_boxes(labels, only).items():
        inside = labels[box] == label
        local = np.zeros((inside.shape[0] + 2, inside.shape[1] + 2))
        local[1:-1, 1:-1] = inside
        for contour in measure.find_contours(local, .5):
            step = min(every, max(1, (len(contour) - 1) // 8))
            if step > 1:
                contour = np.concatenate([contour[:-1:step], contour[-1:]])
            corners = contour[:, ::-1] + np.array([box[1].start, box[0].start]) - .5
            result.append({"id": label, "points": corners.tolist()})
    return result

def without_labels(labels, ids, file: Path | None = None):
    """A new plane in which these labels are gone; that of a large field is written to ``file`` if there is one."""
    layer = scratch_plane(labels.shape, np.uint32, file)
    for rows in band_rows(labels.shape):
        band = np.asarray(labels[rows])
        layer[rows] = np.where(np.isin(band, list(ids)), 0, band)
        let_go(labels, layer)
    return layer


def apply_label_edit(labels, operation, ids, polygon, *, allowed_mask=None, file: Path | None = None):
    """Edit one original-coordinate plane without assigning biological meaning.

    ``allowed_mask`` is where a drawn region may lie: a mask of the plane, or what gives the mask of a part of it.
    The edited plane is a new one; that of a large field is written to ``file`` if there is one.
    """
    validate_label_array(labels)
    if len(set(ids)) != len(ids):
        raise ValueError("invalid_edit_labels")
    available = label_areas(labels)
    if any(i not in available for i in ids):
        raise ValueError("unknown_label")
    last = max(available, default=0)
    if operation in ("add", "split") and last == np.iinfo(np.uint32).max:
        raise ValueError("label_id_exhausted")

    if operation in ("add", "replace"):
        window, selected = polygon_window(labels.shape, polygon)
        if operation == "replace" and len(ids) != 1:
            raise ValueError("replace_requires_one_label")
        target = ids[0] if operation == "replace" else last + 1
        present = labels[window]
        if (selected & (present > 0) & (present != target)).any():
            raise ValueError("overlap_requires_explicit_merge")
        if allowed_mask is not None:
            if callable(allowed_mask):
                allowed = allowed_mask(window)
            elif (not isinstance(allowed_mask, np.ndarray) or allowed_mask.dtype != np.bool_
                    or allowed_mask.shape != labels.shape):
                raise ValueError("invalid_allowed_mask")
            else:
                allowed = allowed_mask[window]
            if (selected & ~allowed).any():
                raise ValueError("label_outside_allowed_mask")
        layer = without_labels(labels, (target,), file)
        layer[window][selected] = target
        return layer
    if operation == "delete":
        if not ids:
            raise ValueError("select_labels")
        return without_labels(labels, ids, file)
    if operation == "merge":
        if len(ids) < 2:
            raise ValueError("merge_requires_multiple_labels")
        layer = without_labels(labels, (), file)
        for rows in band_rows(layer.shape):
            layer[rows][np.isin(layer[rows], ids)] = min(ids)
            let_go(layer)
        return layer
    if operation == "split":
        if len(ids) != 1:
            raise ValueError("split_requires_one_label")
        window, selected = polygon_window(labels.shape, polygon)
        selected &= labels[window] == ids[0]
        if not 0 < np.count_nonzero(selected) < available[ids[0]]:
            raise ValueError("split_requires_partial_region")
        layer = without_labels(labels, (), file)
        layer[window][selected] = last + 1
        return layer
    raise ValueError("unsupported_label_operation")


def apply_compartment_edit(labels, nuclei, compartment, operation, ids, polygon, *, file: Path | None = None):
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
        window, selected = polygon_window(labels.shape, polygon)
        parents = np.unique(nuclei[window][selected])
        parents = parents[parents > 0]
        if len(parents) != 1:
            raise ValueError("nucleolus_outside_parent")
        try:
            return apply_label_edit(labels, operation, ids, polygon, file=file,
                                    allowed_mask=lambda window: nuclei[window] == parents[0])
        except ValueError as exc:
            if str(exc) == "label_outside_allowed_mask":
                raise ValueError("nucleolus_outside_parent") from None
            raise
    if operation == "merge":
        pairs = label_pairs(labels, nuclei)
        if len(set().union(*(pairs.get(i, {}) for i in ids)) - {0}) > 1:
            raise ValueError("nucleoli_span_parents")
    return apply_label_edit(labels, operation, ids, polygon, file=file)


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

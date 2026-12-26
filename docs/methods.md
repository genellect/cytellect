# Scientific contract

Intended semantics; see handoff.md for unimplemented/untested parts.

Original grayscale pixels are immutable. Detection normalization and display LUTs never alter measurements. Label masks use original coordinates. Each nucleolus has exactly one containing nucleus; nuclear edits invalidate dependent children.

The recorded `dapi` key is the historical nuclear-stain channel role. It does not establish that the acquired dye was DAPI: published inputs also use Hoechst or DRAQ. Methods template 1.0.0, the first explicitly versioned template, therefore describes the nuclear-stain channel and names the recorded role without inferring chemical identity. The researcher must supply the actual stain identity from acquisition records when preparing the manuscript. This wording correction does not alter channel mapping, detection parameters, measurements or statistics; previously exported Methods may still contain an unsupported DAPI claim and should be reviewed before reuse.

Background b is the median of a confirmed background ROI. Export raw values and x-b values; native negatives remain signed. Intensity integral is sum of pixels. It is not normalized concentration.

Nucleus N, nucleolar union U, nucleoplasm P=N minus U. Measure N/U/P separately; cell-level U mean is pixel-weighted, with object measurements in a separate table. Native index is log2(mean(P-b)/mean(U-b)), defined only when both means are positive. Empty/invalid compartments produce explicit missing reasons.

Measurement output protocol 1.1.1 adds explicit nucleoplasm area in original-image pixels and, only with a known pixel size, square micrometres. Nucleus area equals nucleolar union area plus nucleoplasm area. The compatibility recipe also reports these original-coordinate areas while retaining its separate historical intensity measurement grid. A GFP-only recipe reports both NCL compartment areas as missing, not zero; intensity formulas are unchanged.

Per-nucleus nucleolar states retain detector evidence: `candidate`, `no_candidate`, or `indeterminate`. An empty mask without recorded detector evidence is `unclassified`. Editing a nucleus sets affected parents to `review_required`; unchanged parents keep their prior states. Explicit manual nucleolar edits yield `candidate` or `no_candidate`. The compatibility recipe retains `legacy_candidate`/`none_after_edit`, and GFP-only analysis uses `not_measured_recipe`. These states accompany the masks in provenance and reproducible measurement exports; an empty mask alone never proves a failed or negative detection.

A recoverable exception in a nucleus's candidate operation produces `processing_failed`; its nuclear NCL/GFP measurements are retained, while both unestablished NCL compartments, their areas/counts and ratio are missing. Partial candidate pixels are discarded, never reported as zero biological signal. Review, statistical analysis and replay require successful re-detection/manual correction or an explicit reasoned nucleus/field exclusion. A blanket acceptance of invalidated masks does not clear processing failures. Diagnostic measurement exports remain available and retain the failed-object count and states. Fatal input, nuclear detection, memory and JVM failures still fail the field visibly.

The accepted OME-TIFF subset is a single grayscale image with Z=T=1, one to three channels and exactly one physical TIFF IFD per channel. The records of 2003–2009 are read as well: `PixelType` for `Type`, and `LogicalChannel` beside the pixels. The number of channels is `SizeC`; the descriptions only name them, and when they are not one for each channel, or state another order, the channels have no name and no detector settings. TiffData must cover every channel exactly once, without missing or reused IFDs; dimensions, dtype and pixel data extents must agree. Missing acquisition planes are rejected before decoding, never synthesized as zero intensity. PlaneCount (until 2009 NumPlanes) defaults to the number of IFDs unless IFD is explicitly given, when it defaults to one; FirstC/Z/T default to zero. These defaults follow the [primary OME-TIFF specification](https://docs.openmicroscopy.org/ome-model/6.2.2/ome-tiff/specification.html#the-tiffdata-element). The broader format permits unused extra IFDs and multifile data, but this initial supported subset rejects them explicitly. A renamed file's self UUID is allowed without following its filename; external UUID references are rejected.

NCL-defined regions can change with NCL redistribution. Record the region definition and limitation. DAPI-low is a separate definition. Missing candidates are never substituted with the nucleus/top fraction in native mode.

Legacy RGB/resizing/background/clipping/epsilon and whole-nucleus/high-NCL ratio are a separate versioned recipe. Exact reproduction is unverified at this checkpoint.

GFP gate uses confirmed negative control or exploratory manual/batch Otsu; reference group does not automatically mean negative. Save transform, threshold/range and reasons.

GFP selection output protocol 1.1.1 also marks any manually supplied upper intensity bound as exploratory, including maximum-only filtering or an upper bound combined with a confirmed negative-control lower threshold. This metadata correction does not change inclusion arithmetic or clip negative background-corrected values.

Native signal QC protocol 1.0.0 adds a warning-only diagnostic for nuclear, nucleolar-union and nucleoplasmic NCL and nuclear GFP: corrected compartment mean divided by `1.4826 * median(abs(background_pixels - median(background_pixels)))`. The denominator is spatial background dispersion, not an estimated standard error or photon-noise model. The signed ratio is retained. A zero/invalid denominator, unavailable channel, empty compartment or failed candidate calculation produces a missing diagnostic and a fixed reason; no epsilon or infinite value is substituted. The original nonpositive compartment-ratio warning remains independent.

`Recipe.native_signal_qc_minimum_ratio` is an optional nonnegative finite threshold, initially unset. With a threshold, ratios strictly below it are labelled weak; equality is not below. Without it, finite ratios remain visible and the warning flag is missing (`threshold_not_set`). There is no validated universal cutoff. Warnings never change masks, intensities, GFP selection, exclusions or statistical inclusion; the researcher explicitly reviews any exclusion. The threshold is saved in the immutable recipe, can be updated through existing-mask remeasurement and is exported with each diagnostic/reason. This native-only metadata protocol does not change measurement protocol1.1.1, GFP selection protocol1.1.1 or the separately versioned legacy DAPI-SNR QC.

Aggregation: field median → sample mean → independent-unit mean. Predeclared Welch/paired tests use Holm families. Exploratory group/GFP/date regression uses field-clustered SE; verify rank/confounding/controls and few clusters. Cell counts are not independent replicate counts.

New opt-in generic comparison 2.0.0 and association 1.0.0 extend these methods
without rewriting historical requests. [Common statistics](common-statistics.md)
defines the rank tests, multi-group omnibus, matched-unit associations,
permutation policy and separately versioned Methods/figures. Their applicability
depends on the recorded experimental design and acquisition review.
Executable workspace association proposals require both axes to name the same
explicit measurement region. Cross-region associations and implicit region
axes are unsupported; use separate descriptive analyses until a dedicated
source-matching contract is available. Saving or restoring a proposal must not
silently substitute another region for either axis.

References:
- [StarDist](https://imagej.net/plugins/stardist)
- [Nucleolar fluorescence quantification](https://link.springer.com/article/10.1186/1471-2121-12-25)
- [SuperPlots](https://pubmed.ncbi.nlm.nih.gov/32346721/)
- [CellProfiler examples](https://cellprofiler.org/examples)

## Values of any type, any number of channels, any size (2026-12-25)

Every measurement protocol takes a plane as its file has it: 8 to 64-bit integers with or without a sign, and 16, 32 or
64-bit floating-point numbers. A field can have any number of channels and any side. What a plane of 8 or 16 bits without
a sign, up to 4,096 px a side, gives has not changed.

**Measured values.** All arithmetic is in 64-bit floats. Sums of 32 and 64-bit integers are added as integers and rounded
once, so that no count is lost; negative values stay negative. A pixel that holds no number (NaN, infinite) is left out of
every value. The region's row and the channel's provenance count such pixels (`missing_pixels`, absent where there are
none); the area still counts them, and an integral is mean × the pixels with a number. A region without any number has no
intensity, with the reason `no_pixel_with_a_number`. `storage_maximum` is the largest number of the type, and the
acquisition limit may be any positive number. The automatic background (protocol 4.0.0) uses the values as they are; its
floor of one storage unit is, for fractions and for numbers beyond 16 bits, one step of the 16-bit copy described next, and is
recorded (`value_step`).

**What a detector sees.** StarDist, ImageJ, Cellpose and the nucleolar detectors take 8 or 16 bits. A plane of another type
is copied for them, once per field and channel, on one straight line (`pixel_values.py`): whole numbers that fit into 16
bits stay what they are (moved to begin at 0 if some are negative); other values go from 0, or from the smallest one if any
is negative, to the largest one, in 65,535 steps. Where a few stray values would press everything else into a few steps
(more than 100 times the range from the 0.01st to the 99.99th percentile), the line ends at those percentiles and values
beyond it are cut to its ends. A pixel without a number is 0. The line, and how many pixels were cut or had no number, are in
the provenance of the detection (`copies_seen_by_the_detector`) and in the exported Methods. A manual threshold is given in
the values of the image and carried onto the line. The hash that binds saved outlines to their image is that of the plane
itself. The measurement never uses the copy. Of a stack along Z an import measures the sum of the planes, and the detectors see
their largest values ([design](drafts/open-any-image/plan.md)): copy, threshold and hash are then those of that plane.

**Large fields.** Planes and outlines are read from their files in bands of rows and inside the bounding box of a region, so
that memory follows the band and the region, not the field; the results are those of the field in one piece. Detection in
tiles is described [below](#detection-in-tiles-nuclear-detector-protocol-130-2026-12-25). Nucleoli are looked for in parts of a
field that hold whole nuclei, so that nothing is joined; the detectors that estimate the noise of a field (nucleolar 2.2.0,
Cellpose 4.2 and 4.3) then estimate it per part, and the record of each part says so. ImageJ's positive regions get one
threshold for the whole field and are put together where they touch across tiles. Cells (Cellpose) are detected in
overlapping tiles that all carry the 1st and 99th percentile of the whole field. Label numbers up to 2³² − 1 are kept: where
a detector stores labels as 32-bit floats, which cannot tell numbers from 2²⁴ on apart, it works on compact numbers and the
saved ones are put back.

**Comparison.** Images of one comparison that hold different types of numbers can lie on different scales (an 8-bit export
beside 16-bit originals). They are described with their means and runs, and the test is withheld
(`acquisition_value_types_differ`), as for different exposures.

**Limits that stay, and what happens at them.**

| Limit | Value | Reason | What happens |
|---|---|---|---|
| Pixels of the copy in which nuclei are detected | 4 × 10⁸ | The work grows with it: about 6 processor seconds per 10⁶ pixels | A larger copy is made this large; the record holds both sizes |
| Enlargement for small nuclei | 3 times | Nine times the work; four times found hardly more | Smaller nuclei are looked at in the copy enlarged three times |
| Time of a job | 1 hour for up to 5 × 10⁷ pixels of its fields, more in proportion | Ends a job that hangs | `job_time_limit`, as before |
| Outlines as an ImageJ ROI set | 10⁶ runs of pixels per field | ImageJ keeps every run as an object | A note takes the place of the file; `labels.tif` holds the same regions |
| Side of a picture on the screen | 4,096 px | What a screen shows at once and every browser draws | A larger plane is shown smaller by a whole number (`pixels_per_picture_pixel`), its outlines with fewer corners |
| Channels that the assistant is told about | 6 | The deployed service reads no more | Those with a chosen role, then those with a known stain |

## Automatic workspace: raw measurement protocol 3.0.0

The initial workspace can measure nuclear area and raw channel intensity before a
background ROI or experimental design is available. This is a separate protocol,
not a background value of zero: policy `1.1.0/raw_intensity`, report/table `3.0.0`,
bundle `/3`, measurement Methods `1.3.0`. Corrected values are null with
`background_not_established`. Existing corrected protocol 1 and area-only protocol
2 retain their definitions.

Policy `1.3.0/raw_intensity` (2026-12-25, Methods `1.5.0`) gives the same values and records beside them, for every channel,
the [level of the background](#background-level-200-2026-12-25) or the reason why there is none. It is subtracted from no
value of the table: whether a background is subtracted is decided for all images of a figure together
([how brightness is decided](#how-brightness-is-decided-100-2026-12-25)). Every measured region and,
for compartments and cells, every nucleus of the source revision is left out of the background. Policy `1.4.0/raw_intensity`
(2026-12-26, Methods `1.6.0`) adds to every nucleus the mean and the number of pixels of
[the ring around it](#the-ring-around-a-nucleus-100-2026-12-26), `ring_mean` and `ring_px`, and changes nothing else. New analyses that the server
plans use 1.4.0; the screens of the PC name 1.3.0. An
analysis that holds raw values keeps their version for the images that are added to it (`region_enqueue.raw_version_of`), so
that one figure never mixes them. Tables of 1.1.0 and 1.3.0 stay as they are and replay to the same bytes.

For each original-coordinate label and channel, mean and median use all original
pixels that hold a number; integrated intensity is their sum. Storage-limit and recorded
acquisition-limit fractions remain distinct. Calibration is never inferred.
Recipe `region-2d/1.2.0` records whether the nuclear role came from recorded stain
information or a user's role selection. Filename evidence is not an acquisition
confirmation, and role adoption is not a segmentation review. NCL is measured as
an acquired channel; this generic recipe does not define nucleoli or NCL ratios.

Automatic descriptive output carries `source_review=automatic_unreviewed`,
preserves source revisions and failed-field checks, and does not mark masks as
reviewed. It contains observed points and field summaries, with no inferred
biological replicate count, p-value or inferential confidence interval. The
existing reviewed, design-aware comparison routes remain separate. Revising a
mask or exclusion creates a new measurement version; figure styling does not.

## Automatic background candidate: measurement protocol 4.0.0

Policy `1.2.0/automatic_background` measures the raw protocol 3.0.0 values and
adds corrections from an automatic background candidate (algorithm
`cytellect-automatic-background` 1.0.0). It is recorded as
`background_source=automatic_candidate`, `confirmed=false`; it is never a
human-confirmed ROI. A request cannot combine it with ROI backgrounds
(`region_automatic_background_roi_conflict`); confirmed ROIs keep protocol 1.0.0.

Per field and channel, on original pixels only:

1. Exclusion: every labelled pixel of the measured region set (for compartment
   recipes also every source nucleus, including excluded nuclei), dilated by a
   Euclidean 8 px perinuclear margin; plus bright pixels strictly above
   `median + 3 × 1.4826 × max(MAD, 1)` of the remaining pixels of that channel.
   The one-unit MAD floor keeps quantized low-signal backgrounds usable (for
   fractional values one step of their 16-bit copy). Otsu is
   not used because it also splits unimodal noise.
2. Tiles: 32 × 32 px from the origin; partial edge tiles are dropped. A tile is
   eligible with ≥ 90 % unexcluded pixels.
3. One rejection pass on eligible tiles, using unexcluded pixels: reject a tile
   whose median m satisfies `|m − median(m)| > 3 × 1.4826 × MAD(m)` or whose MAD d
   satisfies `d > median(d) + 3 × 1.4826 × MAD(d)`.
4. At least 4 retained tiles whose centres lie in at least 3 image quadrants
   (centre at or after half the extent belongs to the lower/right quadrant).
5. B = unexcluded pixels of retained tiles; `b = median(I[B])`. Corrected mean
   `mean(I[R]) − b`, corrected median `median(I[R]) − b`, corrected integral
   `ΣI[R] − |R|b`; signed, unclipped.

Failure (`automatic_background_insufficient_tiles` or
`automatic_background_insufficient_coverage`) leaves that channel's corrected
values null with the reason; raw values and other channels are still reported
and the field does not fail. Provenance records the constants, bright threshold,
exclusion and background mask hashes, eligible/rejected/retained tile counts,
quadrants and the retained tile-median range. Synthetic counterexamples are
tested: a confluent field and one-sided background fail; a linear illumination
gradient is not removed (b is one global median, the tile-median range shows the
spread); a local diffuse blob is excluded; field-wide diffuse signal is reported
as background, which is why the candidate is never treated as confirmed.
On public JUMP images (cpg0016) dense fields with few gaps between cells had tiles on
the cells retained, so the estimate rose with density and changed the difference between
a dense and a sparse group (for means and medians, corrected difference = raw difference -
difference in `b`; an integrated value shifts by `b` times its area).
No cut-off on the recorded tile statistics separated those fields from correct ones, so
none is applied: the statistics view shows `b` per field and group instead
([measurement](drafts/fast-intuitive-analysis/plan.md)).
Reproducibility exports use bundle format `/4` with measurement Methods 1.4.0.
Descriptive and comparison Methods (statistical Methods templates 1.0.0 and 1.1.0) describe
protocol 4.0.0 sources from their saved provenance, as listed in
[Statistical Methods documents](statistical-methods.md); common statistics name
the automatic candidate median as the correction basis. None of these steps
recalculates or alters the measured values.

## Background level 2.0.0 (2026-12-25)

`cytellect-background-level` 2.0.0 (`background_level.py`) is what the
[raw measurement](#automatic-workspace-raw-measurement-protocol-300) of new analyses records for every colour. The automatic
background candidate above and its protocol 4.0.0 stay as they are. It is written for whole numbers and fractions, single
planes and added stacks, and reads a large field in bands. Per field and colour, on original values:

1. A pixel is free when it holds a number and lies more than 8 px (Euclidean) from every measured region and every nucleus.
2. Blocks of 16 × 16 px from the origin; what is left over at the far edges is not used. A block is looked at when at least
   half of its pixels are free, and its level is the median of these.
3. The background is the 5% quantile (linear interpolation) of the levels.
4. Blocks whose free pixels all hold one value are left aside while there are others: the black border of a stitched or
   turned image is no background.

Without a block there is no level but a reason (`background_level_no_free_block`), and never a background of zero.

**Why.** Protocol 1.0.0 needs four clean tiles in three quarters of the image. It finds none where cells lie close together,
where the image is small, where the cells lie on one side, and on clean images whose dark pixels all hold the same value; and
between dense cells it can take the cytoplasm for background, so that its level rises with the number of cells. Both were
compared with the brightness of squares without any cell, marked by eye on public images before a method was run on them. The
error is given in percent of the brightest nuclei of the colour. The rule was chosen on 23 fields of S-BIAD1013, idr0019,
S-BIAD1349, Zenodo 6643470 and 14228726 and then run once on 20 fields of six other studies (S-BIAD1494, S-BIAD1495,
S-BIAD1294, Zenodo 8325281, 19055391, 11237850), whole and cut into pieces:

| Studies not used for the choice | 1.0.0 finds a level | nine of ten within, worst | 2.0.0 finds a level | nine of ten within, worst |
|---|---|---|---|---|
| Pieces of 128 px (85) | 25% | 23%, +38% | 100% | 7%, +23% |
| Pieces of 256 px (61) | 74% | 17%, +28% | 100% | 6%, −8% |
| Pieces of 400 px (37) | 86% | 14%, +22% | 100% | 7%, −8% |
| Whole images (20) | 90% | 8%, +13% | 100% | 6%, −8% |

In 26 dense confocal images of another study (Zenodo 7950222), 1.0.0 finds a level in 8 to 11 of them, depending on the
colour, and 2.0.0 in all.

**Limits.** The level is that of the darkest part: on average 1 to 2% of the brightest nuclei too low, and up to 11% where the
illumination is uneven (Zenodo 7950222). Where cells cover a small image altogether it is that of the thinnest cytoplasm (up
to +43% in pieces of 128 px of the studies it was chosen on). In tissue without any gap nothing tells the background from
the tissue, and the level says nothing about it. Pixels are not corrected for uneven illumination.


## The ring around a nucleus 1.0.0 (2026-12-26)

Most antibodies stain something else than the nucleus. `stain-ring/1.0.0` (`stain_ring.py`) measures the cell next to its
nucleus without an outline of the cell. A pixel belongs to the ring of a nucleus when it

- lies in no nucleus,
- lies more than 0.5 µm and at most 3 µm from the outline of this nucleus (Euclidean distance between pixel centres), and
- is nearer to it than to every other nucleus. A pixel that is as near to two belongs to neither.

The ring begins half a pixel out where a pixel is wider than 1 µm, and is never thinner than one pixel. Without a recorded pixel
size the middle nucleus of the image (by area) is taken to be 12 µm wide; the table records the lengths, the pixel size and where it is
from. The mean is that of the pixels with a number, on unchanged values. A nucleus without any such pixel has no ring, which
stops nothing. Only the region set `nuclei` has rings. A pixel size that is corrected later changes areas, not a measured ring.

Published rings begin 0 to 3 µm from the nucleus and are 1 to 8 µm wide, for example 2.64 µm
([10.1038/s41556-023-01266-x](https://doi.org/10.1038/s41556-023-01266-x)) or 2 to 10 µm
([10.1016/j.cels.2018.05.011](https://doi.org/10.1016/j.cels.2018.05.011)). Wide ones leave the cell: with 10 µm, NF-κB of
endothelial cells without TNF (S-BIAD1294) was called nuclear.

The rings take 0.4 s of processor time for an image of 2,048 × 2,048 pixels with 500 nuclei and three channels, beside 0.8 s for the
rest of its measurement. One detection of such an image took 105 s, with the start of Fiji and on a busy computer.

## Planes of an imported field (field-reading/1.0.0)

An [import](generic-regions.md#imports) takes from the chosen files one measured plane for each colour and, where it is
another one, the plane on which outlines are detected (2026-12-25). Values are those of the file: nothing is scaled, clipped
or filled in. `image_info.reading` records what was taken.

**Along Z.** For the planes I_z of a colour, the measured plane is their sum S = Σ I_z, pixel by pixel, and the outline
plane is their largest value at each pixel. The step between the planes is recorded and does not enter the value. A
background is subtracted from S. Where it is one value b_z in each plane, this is the same as subtracting it from each
plane, because Σ (I_z − b_z) = S − Σ b_z; estimated from the pixels of S, it can differ from the sum of the single
estimates by their noise. The type of S follows from the type of the planes and their number and never from the values, so
that all sums of an experiment have one:

| Planes | Sum |
|---|---|
| 8 bits | 16 bits up to 257 planes (256 with a sign), else 32 |
| 16 bits | 32 bits |
| 32-bit whole numbers | 64-bit floats, exact up to 2⁵³ |
| Floats | The type of the planes, added in 64 bits |

The sum was chosen because it changes least with how far a stack goes beyond the nucleus. In one public stack of HeLa cells
with 14 planes, three planes at each end were left out: the mean projection of the same nuclei changed by a factor of 1.54 to
1.65, the background-corrected sum by 8 to 14 %. Two sums can be compared where both stacks hold the whole nucleus and have
the same step; a [comparison 3.0.0](#how-brightness-is-decided-100-2026-12-25) multiplies them by the step. S also holds the light from above and below the nucleus: for a ratio of two compartments, or where two stains
overlap, one plane should be chosen. Then that plane is measured, and outlines are detected on it.

**Planes without a record of what they are.** Up to four are taken as colours. Of more, the one in the middle (number n/2,
counted from 0) is measured, and none are put together: nobody knows that they are heights.

**In time.** The first time point is measured, or the one that was chosen. Its number, and its time from the first one where
the file records it, are saved.

**Red, green and blue.** Of a picture in these three, at most 4 million evenly spaced pixels are looked at. A pixel counts as
shown when its largest value is above 12/255 of the range (255, or the largest value of a picture with more bits).

- *Equal*: in at least 99 % of the shown pixels the three differ by at most 2/255 of the range. One colour is measured.
- *Bright ground*: the median of the smallest of the three is above 0.2 of the range, as with DAB, H&E or a photograph. Three
  colours; the field is marked, because there a larger value means less stain, and only number and area mean something.
- *One hue*: with the smallest of the three taken off, at least 97 % of the colour points in one direction (cosine 0.9 or
  more to the mean). The plane that holds most of it is measured.
- Everything else is three colours.

Values of a TIFF, PNG or JPEG of this kind are those after the picture was adjusted for the eye. The axis of a figure, the
Methods and the table of an export (`intensity_source=display_code_rgb`; `sum_of_z_planes` for a sum) say so.

**Numbers of regions.** A picture of whole numbers is set aside as a drawing of outlines when at least 90 % of horizontal
neighbours are equal, it holds two numbers or more besides 0 and fewer than one for 16 pixels, and each number is one piece
(at most 5 % more pieces than numbers).

**The same cells twice.** Fields of one file whose stage positions are closer than a quarter of the narrower field, and at
least 1 µm, name each other (`same_place`). They stay fields: whether they are repeats is for the researcher to say.

## Generic display-RGB input transform 1.0.0

Generic region inputs may explicitly select `input_mode=display-rgb`. Each uint8 RGB/RGBA TIFF becomes one measurement plane by `max(R,G,B)`; alpha is ignored. The original resolution and original files are retained. Unlike the historical NCL compatibility recipe, this input transform does not resize, clip corrected values, or apply a legacy epsilon. This is a display-code measurement, not recovery of acquired raw fluorescence: an acquisition LUT, gamma or clipping cannot be inverted. The input mode is retained in immutable field snapshots and replay, Methods records the transform, and measurement CSV identifies `intensity_source=display_code_max_rgb`. Native remains the default and continues to reject RGB. Measurement contracts accept any number of explicitly mapped planes, the former upload routes up to four; no plane or duplicate is silently discarded. The nuclear detector still requires an adopted or confirmed defining role, and does not infer stain identity from RGB colour.

Display-RGB input transform 1.0.0 and native acquired grayscale intensities are different measurement sources. Generic descriptive/comparison preparation rejects pooling these sources for intensity outcomes, even when channel labels and stains match. Area outcomes may combine them because canonical mask areas retain their pixel/calibration definitions. Statistical Methods explicitly identify display-RGB values as max(R,G,B) display codes; they are not acquired raw fluorescence. This admission guard does not change the underlying measured numbers.

Signal-area recipe 1.3.0 (`fiji_positive_regions`) applies the fixed Fiji/ImageJ threshold and connected-component engine to one explicitly selected acquired channel. Default Otsu is an exploratory per-field threshold, with optional explicit manual threshold; smoothing, minimum area and touching-region splitting are saved detector settings. Signal areas are independent region revisions and do not establish nuclei, whole cells, nucleoli, or biological GFP/NCL positivity. Measurements use unchanged original-resolution measurement planes; display-RGB conversion remains separately recorded. Reusing a mask requires the same source, defining channel, detector settings and input pixel hash; nucleus revisions remain available separately.

Compartment recipe 1.4.0 pins an immutable successful nuclear revision from the same workspace and field. Its canonical mask file/hash and original image identity are checked before NCL compartment detection and again during mask reuse. Previously excluded source nuclei remain excluded. NCL-enriched candidate labels retain parent nuclear IDs in detector provenance; nucleoplasm is the original nucleus minus the candidate union only for eligible parents. Every parent state and missing reason is preserved, including indeterminate/no-candidate/processing-failed parents and empty nucleoplasm after subtraction. Missing parents never become fabricated zero-valued compartment observations or whole-nucleus nucleoplasm. Compartment revisions preserve the original nuclear revision and have independently selected region-set IDs and saved detector parameters.

## Explicit nuclear detection scale

Generic nuclear recipe 1.5.0 records an explicitly selected `detection_max_side_px`
(integer, 64 or more). Only the detector copy is reduced: no upsampling is performed,
the existing capacity bound still applies, and measurement pixels remain at their
original resolution. Detector protocol 1.2.0 records requested and actual shapes,
the pixel-centre transform and canonical restored-label hashes. Labels are restored
with nearest-neighbour pixel-centre mapping before original-pixel measurement.
Changing scale requires a new detector run and invalidates dependent compartments;
it cannot reuse masks produced with another scale. Omitting scale in a 1.2.0 request retains the
older capacity-based behavior; without an explicit scale the workspace uses recipe
1.9.0 below, which sizes the detection copy from the nuclei themselves.

Scale is an experimental setting, not an accuracy guarantee or a universal default.
The StarDist [FAQ](https://stardist.net/faq/#do-i-need-to-rescale-my-images-how-do-i-know-which-pixel-resolution-is-required)
describes input object-size mismatch as one possible source of oversegmentation.
Inspect boundaries on representative fields before applying a scale to a batch.

## Automatic nuclear detection scale (recipe 1.7.0, nuclear-size/1.0.0, 2026-10-07)

Since 2026-12-25 new runs use [nuclear-size/1.2.0](#nuclei-at-the-size-at-which-they-explain-the-image-recipe-190-nuclear-size120-2026-12-25) or [1.3.0](#small-nuclei-and-large-fields-recipe-190-nuclear-size130-2026-12-25); saved 1.0.0 records replay as described here.
Without an explicit size, the workspace requested nuclear recipe 1.7.0. Per
field, the typical nucleus diameter is estimated from the defining (nuclear)
channel's measurement plane:

1. block mean to a grid whose long side is at most 512 px (integer factor f);
2. Gaussian smoothing, sigma 2 grid px, so chromatin texture inside a nucleus merges;
3. Otsu threshold, hole filling, 4-connected components of at least 16 grid px;
4. the area-weighted median component (the component size that covers half of
   the foreground), converted to an equivalent-circle diameter D in original px.

The detection copy's long side is `round(L × 40 / D)` for an image of long side L,
bounded to 64–2048 px; when that is not smaller than L the image is not reduced
beyond the existing capacity bound and is never enlarged. Measurement pixels,
the detector, its parameters and the label restoration are those of recipe 1.5.0.
The estimate (grid factor, threshold, component count, D or a missing reason) and
the chosen size are recorded per field (`detection_scale`); a saved mask can only be
reused under the same scale protocol.

The target (40 px) was chosen from real-Fiji runs: on the public BBBC007 nuclear
image enlarged six times, target diameters of 24–40 px reproduced the
original-resolution count (115 → 116–118) while 48 px or more split nuclei; on
owner-supplied Airyscan images (validated privately, not published) 24–40 px gave
whole-nucleus masks while the capacity-only path split nuclei into hundreds of
fragments. Labels are restored from the reduced copy, so their edges are coarser by
the reduction factor; inspect and correct boundaries before measurement. Touching
nuclei that merge in the coarse estimate enlarge D and reduce the copy further;
choose an explicit size (recipe 1.5.0) when that happens. A real-Fiji regression
test (`tests/test_nuclear_scale.py`, BBBC013 enlarged six times) requires the
automatic scale to reproduce the original count within 10% and confirms that the
capacity-only path does not.

## Automatic nuclear detection scale (nuclear-size/1.1.0, 2026-11-21)

From 2026-11-21 to 2026-12-24 new workspace runs recorded `detection_scale: nuclear-size/1.1.0` in recipe 1.7.0, and
saved records replay with it. The estimate is that of
1.0.0 with one added step: after the Gaussian smoothing, the large-scale background of the grid is
subtracted (grey opening with a square whose side is a quarter of the grid's long side, rounded up to an odd
number of grid pixels, `nearest` edges) before the Otsu threshold. The opening side is recorded with the
estimate (`background_opening_side_grid_px`).

Cause (public DS6b, [validation report](public-nucleolar-shape-validation.md#核の検出が壊れた視野の原因)):
in fields whose nuclear channel carries a background brighter than the nuclear contrast over a large part
of the field (out-of-focus or mounting-medium fluorescence, uneven illumination), the single Otsu threshold
of 1.0.0 selected that background; the area-weighted median component spanned 35–73% of the field, the
estimated diameter was 316–1,107 px instead of about 50–64 px, the detection copy shrank to 64–146 px and
StarDist returned one nucleus for the field. On the 360 DS6b fields, 1.1.0 changed the other estimates by
−3.6% to +0.2% (5th–95th percentile) and brought all 16 fields above 100 px to 61–89 px.

Limits: structures wider than the opening are treated as background; on a synthetic check a single nucleus
wider than about half the image's long side is underestimated (choose an explicit size, recipe 1.5.0).
StarDist's own field-wide percentile normalization still misses nuclei inside the brightest background; 1.1.0
fixes only the scale. The real-Fiji regression (`tests/test_nuclear_scale.py`) uses a registered public crop
of one such field (`fixtures/public/nuclear-scale/`) and still requires the BBBC013 ×6 check. Saved 1.0.0
recipes replay with the 1.0.0 estimate, and re-running saved automatically scaled nuclei keeps their protocol
(API and browser); masks are reused only under the same scale protocol. The public demo runtime asks for the
protocols its recordings were made with until the demo is recorded again.

## Nuclei at the size at which they explain the image (recipe 1.9.0, nuclear-size/1.2.0, 2026-12-25)

1.0.0 and 1.1.0 trusted one estimate. Where nuclei touch (tissue, embryos, confluent cultures) that estimate is the size
of the clump, and in an empty field that of the noise: a mouse embryo of about 1,700 nuclei, and an empty field, came
back as one nucleus. New workspace runs use recipe 1.9.0 (`packages/analysis/src/cytellect_analysis/nuclear_detection.py`).
The detector, its parameters and the restoration of the labels are those of recipe 1.7.0.

**Estimate.** On a grid of at most 1,024 px (means of whole blocks, Gaussian sigma 1 grid px) the foreground is what lies
above the Otsu threshold after the background subtraction of 1.1.0 and is brighter than the mean of its surroundings
(a window of a tenth of the long side); holes are filled. A watershed on the smoothed distance map cuts it at its necks.
The typical diameter is that of the part size that covers half of the foreground (parts of 9 grid px or more). When the
estimate of 1.1.0 lies within a factor of 1.6 of it, the estimate of 1.1.0 is used, so that a field that 1.1.0 sized well
gets the same detection copy, and the same nuclei, as before. Between 1.6 and 3 either can be right (nuclei that touch, or
the texture within a nucleus): the detector looks at both sizes, and the better result goes on. Beyond 3 the estimate of
1.1.0 is that of a clump or of the field, and is not used. The copy is sized as in 1.0.0: 40 px per nucleus, never
enlarged.

**Check.** The *explained share* says how much of the image's structure the nuclei found account for. The model of the
image gives every nucleus its own mean and the rest the mean of its surroundings (Gaussian, sigma twice the typical
diameter found, at most an eighth of the long side); the share is 1 − (squared differences from the model) ÷ (squared
differences from the same background without nuclei), on the grid of the estimate. 1 is everything, 0 no more than an
empty field. A detection is kept when its share is at least 0.5, the typical nucleus is not wider than a quarter of the
long side, and it is not smaller than 0.6 of the diameter that was looked for.

**Looking again.** Otherwise the detector runs again in the same engine, never more than three times in all:

- too little is explained, or a typical nucleus spans a quarter of the field: on the finest copy and, when the better of
  the two still explains less than half, on a copy with a third of its side (of the smallest one, when that size was tried
  already);
- smaller nuclei than expected: on a copy with a third of the side, where the texture of a nucleus disappears.

Copies within a factor of 1.35 of each other count as the same size. The detection that explains the image best is kept.
Among those that explain at least 95 % as much as the best one, those with at most 1.5 times the fewest nuclei remain
(whole nuclei, not their pieces), and of these the copy on which a nucleus is nearest to 40 px. A detection whose typical
nucleus is wider than a quarter of the field is left out when smaller nuclei explain at least 80 % as much. When no
detection explains more than 2 %, the one with the fewest nuclei is kept: a field without nuclei has 0 nuclei, which is
a result like any other.

**Given diameter.** `nucleus_diameter_px` in the recipe (original pixels, 2–4,096) takes the place of the estimate and of
the check: the copy follows it, a detection with nuclei smaller than 0.6 of it is followed by one on the coarser copy, and
the detection nearest to the given diameter is kept. The API accepts it for a run; the screen does not offer it.
Since 1.3.0 there is no upper limit to it.

**Record.** `detection_scale` in the provenance of a field holds both estimates (or that the diameter was given), the
diameter used, and for every detection its size, the number of nuclei, their typical diameter and the explained share, and
which one was kept. The exported Methods text states the diameter used and the number of detections for each field. The
share is not shown and asks nothing of the researcher.

**Earlier records.** 1.0.0 and 1.1.0 replay unchanged, and running saved nuclei again keeps their protocol and a given
diameter (API and browser). Masks are reused only under the protocol they were made with. How the size of a detection
copy was chosen belongs to the field: fields of 1.0.0, 1.1.0, 1.2.0 and 1.3.0, with or without a given diameter, can be compared
with each other when the detector's settings agree, and the Methods text names the protocol of every field.
`CYTELLECT_NUCLEAR_SCALE=nuclear-size/1.1.0` in the environment of the server takes the earlier protocol back into use for
new runs.

Limits: where nuclei less than about 8 px wide lie close together, more than half of them can be missed (the copy is never
enlarged; 1.3.0 enlarges it); StarDist normalizes a whole field at once and misses dim nuclei beside bright ones at every size; in super-resolution
images of a single nucleus it finds only parts at every size; and images that are not a nuclear stain (a colour merge, H&E)
give no meaningful nuclei. The methods that were compared, the images and the results by kind:
[validation](public-nuclear-size-validation.md).

## Small nuclei and large fields (recipe 1.9.0, nuclear-size/1.3.0, 2026-12-25)

1.3.0 is the default of the API and of the runs that the server plans; a run that the screen builds itself names 1.2.0 until
the screens for [any image](drafts/open-any-image/plan.md) come. It is 1.2.0 without the bounds that one run of the detector
had set: the copy was never larger than the image, nor than 2,048 px a side and 2.7 million pixels. Saved 1.2.0 records
replay as described above.

**Small nuclei.** After the detections that the estimate asks for, 1.3.0 looks at one enlarged copy when the nuclei found are
narrower than 15 px in the finest copy of one run, or when that detection explains less than half of the image and the
estimate says that the nuclei are that small. In the enlarged copy they are 20 px wide, the least at which StarDist finds
nuclei well; it is enlarged three times at most. When the nuclei found are small only because larger ones lie in pieces
(smaller than 0.6 of the estimate), the coarser copy of 1.2.0 comes first. The detections are then compared by the same rules
as before, and the enlarged one is kept only if it explains the image better, or as well with nuclei nearer to 40 px. A given
diameter leads to the enlarged copy directly. For an image whose nuclei are 15 px wide or more in that finest copy, 1.3.0 makes the
detections of 1.2.0 and gives its result.

**Fields beyond 4,096 px.** The size is looked for once and used for the whole field. Up to three windows of 2,048 px are
taken where neighbouring pixels differ most (mean standard deviation of blocks of 64 px, cut at its 99th percentile; a window
with less than half of the first one's contrast is left out). Each is searched like a field of its own. The window whose
nuclei have the middle size gives the scale, and the whole field is detected once at it. The record holds the windows
with all their detections. Earlier protocols have no result for such a field: they estimate the size on the whole field and
detect it in tiles, too.

The three values (15 px, 20 px, three times) were set on development images only: crops of 37 images of S-BSST265 and
CellBinDB (10x), some binned so that their nuclei are small. How often nuclei are found, and what remains:
[validation](public-nuclear-size-validation.md#130小さな核と1-回の検出に入らない視野).

## Detection in tiles (nuclear detector protocol 1.3.0, 2026-12-25)

A copy larger than one run holds is detected in tiles (`field_tiles.py`). Copies that fit into one run, and are not enlarged,
are detected as before and keep their protocol number.

1. The copy is that of protocol 1.2.0 (anti-aliased bilinear resizing, rounded to the type of the source), made where a tile
   needs it. It is divided into cores of at most 1,152 px that begin at multiples of 64 px; the detector sees each core with
   128 px of its surroundings. The detector's own division of a large input overlaps by 64 px, and its blocks begin at
   multiples of 64 px: a nucleus of up to 128 px whose centre lies in the core is seen whole, with at least as much around it.
2. The brightness is normalized once for the whole copy: the two percentiles of the detector's settings are counted over all
   its pixels, and every tile uses the same two values. A tile without nuclei stays as dark as it is.
3. A nucleus belongs to the tile whose core holds its centre. If two tiles saw one nucleus a little differently, so that both
   or neither claims it, it is kept once: of two that share more than the detector's NMS threshold of the smaller one, the larger
   stays, and one that no core claimed is taken from the neighbour that saw it. Pieces of an object that two tiles
   cut are put together. No nucleus is cut in two or counted twice.
4. Labels return to the original pixels by the nearest pixel centre, as before, numbered 1, 2, 3 … through the field.

The record names the number of tiles, both levels, and how many nuclei two tiles had seen, were taken from a neighbour or
were put together. Compared with one run on the same copy of ten real planes: [validation](validation.md#detection-in-tiles).


## GFP-positive nuclei from negative controls (gfp-gate/2.0.0, 2026-10-06)

`POST /v1/workspaces/{wid}/gfp-gate` labels nuclei of adopted nuclear revisions
as GFP positive when their raw GFP mean exceeds the 99th percentile (linear
interpolation; configurable 50–<100) of the GFP means of nuclei in the fields the
researcher designates as negative controls (untransfected or GFP-negative cells),
computed separately per acquisition date. A date with fewer than 20 control
nuclei has no threshold and its nuclei are unselected with a reason; missing GFP
values are never treated as positive. Pooled-population Otsu is not used because
its threshold moves with the transfected fraction. GFP is a selection or
covariate, never a denominator. The control-distribution approach follows
per-nucleus gates such as Sutton & DeRose, J Biol Chem 2021
(doi:10.1016/j.jbc.2021.100633). Comparisons and figures use it through the
separately versioned nucleus filter below.

## GFP nucleus filter 1.0.0 for comparisons and descriptions (2026-10-06)

Region selections and compartment-summary selections 1.0.0 accept an optional
`gfp_gate` in common statistics request 2.0.0
(`POST /v1/revisions/{rid}/common-statistics`) and in per-field descriptions
(`POST /v1/revisions/{rid}/descriptive`):

```json
{"version": "1.0.0", "gate_protocol": "gfp-gate/2.0.0", "gfp_channel_id": "gfp",
 "percentile": 99, "control_field_ids": ["..."], "keep": "positive"}
```

The filter changes which nuclei enter the unchanged protocols: aggregation
(field median → sample mean → independent-unit mean), tests, Holm family and
per-field summaries are not modified. Without `gfp_gate` every request, result
and figure is byte-identical to before; the absent key is omitted, not `null`.
Generic comparison 1.0.0, region association 1.0.0 and automatic descriptive
previews refuse the filter (`gfp_gate_unsupported_request`,
`gfp_gate_preview_unsupported`).

- GFP value: the raw per-nucleus arithmetic mean of the declared GFP channel in
  the adopted nuclear (`stardist_nuclear`) revision rows of the same fields. A
  nuclear revision is its own source (binding `same_revision`). A nucleoplasm
  revision (`fiji_nuclear_compartment`, `compartment="nucleoplasm"`) is bound per
  field to the nuclear revision recorded in its provenance (`nuclear_source`):
  the nuclear report must still hold that mask revision and canonical mask hash
  and the same nucleus exclusions (binding `parent_nucleus`). Nucleoplasm region
  IDs and compartment-summary rows are parent nucleus IDs and are joined by exact
  ID; a compartment-summary nucleus area must equal the nuclear area, and a
  nucleoplasm region must be strictly smaller than its nucleus. The GFP channel
  identity must equal the field's declared channel. Nucleoli regions, signal
  regions, manual or imported regions and historical revisions without a recorded
  nuclear source are refused (`gfp_gate_nuclear_source_unbound`); any
  disagreement is `gfp_gate_nuclear_identity_mismatch`.
- Threshold: `gfp-gate/2.0.0` unchanged, per acquisition date, from the
  unexcluded nuclei of the designated control fields (percentile 50–<100,
  default 99, linear interpolation, strictly greater is positive, at least 20
  control nuclei). The percentile is the researcher's recorded choice and is
  never searched; changing it is a new, recorded analysis. Every measured field
  needs an acquisition date (`gfp_gate_acquisition_date_required`). Control
  fields must be registered, measured and not excluded
  (`gfp_gate_unknown_control_field`, `gfp_gate_control_field_excluded`).
- Selection: `keep="positive"` keeps `above_control_threshold`;
  `keep="negative"` keeps `within_control_range`. Nuclei with `gfp_missing`,
  `too_few_control_nuclei` or `no_control_threshold` are never kept and never
  zero. Explicit nucleus and field exclusions take precedence and are recorded as
  `nucleus_excluded` when the nucleus is absent from the nuclear rows.
- Ledgers: control fields set thresholds only. Their observations have
  `selection_status="gfp_negative_control"` and their fields
  `status="gfp_negative_control"`; they never form compared units. Unselected
  nuclei keep `selection_status="gfp_gate_unselected"` with `gfp_mean`,
  `gfp_gate_threshold` and `gfp_gate_reason`. An unexcluded unit without kept
  nuclei (`gfp_gate_unit_without_selected_nuclei`) or a compared condition made
  only of control fields (`gfp_gate_condition_only_control_fields`) is refused,
  never dropped.
- Record: `selection.gfp_gate` stores the filter, channel identity, binding and
  per-field nuclear source (revision, mask revision, mask hash and, for a bound
  nuclear revision, the SHA-256 of its report), per-date thresholds, control
  nucleus counts and control field IDs, reason counts, kept counts per field and
  the number of nuclei with saturated GFP. Methods and figure captions state the
  filter, channel, percentile, controls and each date's threshold in English.
  Warnings: `gfp_gated_subset_selected_by_expression_level_not_randomized`
  always; `gfp_gate_dates_without_control_threshold_unselected` and
  `gfp_gate_saturated_gfp_nuclei_present` when applicable.
- Export: analysis bundles omit gated statistics with
  `region_export_gfp_gate_unsupported`, because replay would need the bound
  nuclear revision and control designation, which the bundle does not carry.
- Validation: synthetic numerical tests (hand-calculated thresholds, kept nuclei
  and unit means; tests compared with SciPy) and an owned API/worker job on
  synthetic pixels. Biological validity of a GFP threshold on real data, and an
  end-to-end nucleoplasm run through the Fiji compartment pipeline, are not
  established by these tests.

## Per-nucleus compartment-summary selection 1.0.0 (2026-10-06)

The primary NCL relocation metric, `log2_nucleoplasm_over_nucleolus` (log2 of the
mean nucleoplasm intensity over the mean intensity of the adopted nucleolar union
of the same nucleus; [nucleolar-compartments.md](nucleolar-compartments.md)), and
the channel-neutral `nucleolar_area_fraction` and `nucleolar_count` can be selected
with `selection={"source":"compartment-summary","version":"1.0.0",...}` in common
statistics (`POST /v1/revisions/{rid}/common-statistics`, request 2.0.0) and in
per-field descriptions (`POST /v1/revisions/{rid}/descriptive`). The aggregation,
tests, Holm family and descriptive summaries are the existing, unchanged protocols
(field median → sample mean → independent-unit mean; Welch/paired t,
Mann–Whitney U, Wilcoxon, Welch ANOVA, Kruskal–Wallis; per-field median and
quartiles). Only the observation source is new and separately versioned.

- Source: a reviewed nucleoplasm revision whose recipe has `nucleolar_revision_id`.
  The worker reads each field's `compartment-summary.json` from the revision that
  derived the mask (also for child or cohort revisions that reuse it) after
  checking the saved labels against the report's canonical mask hash. Nothing is
  remeasured; pixel values are raw (`compartment-summary/1.0.0` has no background
  subtraction). A summary with any other value basis is refused.
- Binding and integrity: every nucleus with nucleoplasm must be exactly a region
  of the reviewed nucleoplasm table with the same area, and no other region may
  exist. Each row must satisfy union + nucleoplasm = nucleus area for candidate
  parents, zero nucleoplasm for candidate-free parents, the recorded area
  fraction, and log2 = log2(nucleoplasm mean / nucleolar mean) within a relative and
  absolute 1e-12 (a few units in the last place: the browser runtime's libm can round
  log2 one bit away from the server's; the saved value is used as saved). Nucleus
  geometry must agree across channels. Failures are explicit error codes.
- Observations are nuclei; a nucleus keeps the nucleoplasm region ID (its parent
  nucleus ID). Region exclusions of the nucleoplasm revision and whole-field
  exclusions are honoured and remain in the ledgers. Exclusions applied in the
  nuclear and nucleolar revisions were already applied when the summary was made.
- Missingness: a summary row with a `missing_reason` is a missing observation with
  that reason (`no_nucleolus`, `no_nucleoplasm`, `nonpositive_signal`), never a
  value and never zero. For count and area fraction a candidate-free nucleus is
  missing (`no_nucleolus`): a candidate-free parent does not establish zero
  nucleoli (compartment protocol 1.0.1). Count and fraction therefore describe
  nuclei with at least one adopted nucleolus.
- Acquisition review: the ratio is treated as an intensity outcome (actual
  acquisition batches, a single storage dtype, no condition-confounded batches,
  nucleoplasm-region saturation rejected). Saturation in the nucleolar union is not
  recorded by the summary and is reported as the warning
  `nucleolar_union_saturation_not_assessed`. Count and fraction require the
  explicit equal-spatial-sampling confirmation and a single calibration, as for
  pixel area.
- Records: each source field carries the summary protocol, selection version,
  canonical SHA-256 of the summary and its nucleolar revision identity; figures,
  captions and Methods state the per-nucleus definition and channel/stain.
- Export/replay limit: the region bundle does not carry the nuclear and nucleolar
  source masks needed to regenerate the summary from original pixels. Export lists
  such results in `statistics-omitted.json` (and the export job's
  `statistics_omitted`) with `region_export_compartment_summary_unsupported`
  instead of including them; recomputation from a bundle refuses with the same
  code. Descriptive preview (unreviewed) is not available for this selection.

Numerical tests (`tests/test_compartment_observations.py`) use synthetic pixels
whose per-nucleus log2 values are exact powers of two: two conditions × three
units × two fields give unit means −1, −1.5, −0.5 versus 0.5, 1, 0; Welch's t
matches SciPy, the exact Mann–Whitney U is 0 with p = 2/20, an explicitly
excluded nucleus would change a field median and does not, and the missing nucleus
stays in the missingness ledger. These tests establish arithmetic and source
binding only, not nucleolar segmentation validity or biological interpretation.

## Explicit channel identity corrections

The workspace channel assignment ledger stores the researcher's current channel-to-stain
and analysis-role choices, including an explicitly unknown stain or unused channel.
Saving uses an ownership-checked version comparison; no channel number or display color
establishes a stain. Original upload records and measurement pixels remain unchanged.
New generic-region analyses copy the current confirmed identities and assignment ledger
into their immutable configuration. Existing revisions retain their historical identities,
and batch mask reuse rejects a changed channel identity. Further uploads compare their
identity against the current mapping. Workspace retention removes the mapping with its
other metadata. The optional proposal context uses the current explicit mapping; it does
not rename saved scientific outputs.


### Marker smoothing protocol compatibility

`cytellect-nucleolar-v2/2.0.0` marker detection continues to use Gaussian sigma 0.7 px, including historical recipes whose `smoothing_sigma_px` records another value. Those records are not rewritten or reinterpreted. Its DAPI-poor path continues to use the recorded sigma as before.

Marker-only protocol `2.1.0` uses the recorded `smoothing_sigma_px` (0–20 px), with 0.7 px as the new-request default. Rolling-ball subtraction, threshold definition, rim exclusion, component filtering, coordinates and original measurement pixels are unchanged. Opening an old result or editing an unrelated setting does not upgrade it. An explicit marker sigma edit, a new marker configuration or adoption of a 2.1.0 proposal creates the new protocol configuration; accepted masks remain unchanged until the usual preview/adoption operation. Fiji NCL protocol 1.1.0 is unaffected. This is parameter-semantic compatibility, not a claim of biological validation.

### Marker protocol 2.2.0: nuclei without marker contrast and the physical minimum (2026-11-21, not adopted)

Owner decisions 20 and 22 of genellect/cytellect#257 ([plan](drafts/nucleolar-measurement/implementation.md#82-目的と統計の結果図の決定2026-11-21)).
**2.2.0 failed its pre-registered acceptance criteria on public real images and is not the default; whether to
adopt it awaits the owner's decision.** New marker definitions keep 2.1.0. 2.2.0 is kept as an explicit recipe
(for reproducing the validation) and is not offered in the workspace; neither its form nor `k` is changed after
the evaluation split was seen. Rolling ball, sigma, threshold, rim, solidity and coordinates are those of 2.1.0.
It adds two rules:

1. **Marker contrast against noise.** The statistic of `cellpose-sam-ncl-parent/4.2.0`, unchanged: the original
   marker plane is smoothed with Gaussian sigma 0.9 px (`reflect` edges); the field noise is 1.4826 × MAD of
   (original − smoothed) over nuclear pixels at or below the 75th percentile of the smoothed nuclear pixels, at
   least 0.5 intensity code unit; a parent's signal is the 99th minus the 75th percentile of the smoothed values
   inside it. A parent whose signal is below `minimum_contrast_snr` × noise is `indeterminate`
   (`insufficient_marker_contrast`) before thresholding; its candidates are not adopted. The criterion is
   against noise, never against the enrichment being measured; no object is removed for its brightness. Signal,
   noise and their ratio are recorded per parent. Its `minimum_contrast_snr` is 5, the 4.2.0 value and the
   pre-registered fallback: no value of the grid met every acceptance criterion on the tuning split of the public
   validation, and the one evaluation run did not pass either
   ([report](public-nucleolar-shape-validation.md#判定できない核の規則決定-20)).
2. **Minimum area.** max(`minimum_area_px` (4), `minimum_area_um2` (0.3) converted with the field's confirmed
   calibration, rounded half up); 4 px without a calibration. The applied value and its source are recorded
   (`minimum_area`). An explicit pixel minimum set by the researcher removes the physical minimum. Rim exclusion
   and the rolling-ball radius stay in pixels (not switched in this version).

Under 2.2.0, an indeterminate parent has no nucleolar union or nucleoplasm. The nucleus table reports its nucleolar values
missing with the reason `indeterminate`; compartment-summary statistics describe nuclei with at least one
adopted nucleolus; under `unresolved-as-missing/1.0.0` it is kept in the ledger as missing. Its count, area
and intensity are never 0. Adopted small nucleoli stay in the count, total area and per-nucleolus values; the
nucleus table records each nucleus's object areas (`object_areas_px`) and the field's size breakdown
(`nucleolar_sizes`, for any protocol), and the statistics basis lists indeterminate nuclei only when there are
any. Saved 2.0.0 and 2.1.0 records replay unchanged and ignore the calibration. `dapi_poor` (2.0.0) is unchanged. Detection
correctness is not established: no independent hand-drawn outlines exist (NS-03).

### Measured CSV distribution and SVG source navigation

Explicit descriptive CSV import requires `field_id,value`; study metadata may remain unknown. The historical experimental-unit import remains strict. The descriptive route uses the existing per-field summaries without inferential tests or invented replicates. Comparison rejects incomplete study metadata before queuing. Numerical replay format 2 records the original CSV byte hash, normalized observations, saved descriptive settings, page artifacts and renderer Methods; replay checks the exact original CSV before recalculation.

SVG observation marks carry identities already present in saved result rows. Nuclear or ROI observations return to the saved field, object, measured channel and mask revision. Experimental-unit marks expose their saved constituent observations. These annotations do not generate observations or change measurements, aggregation or statistical tests. The pagination contract remains 2.0.0; presentation renderer 2.1.0 (2026-11-19) draws the publication style (deterministic side-by-side points, the field median as a line, colour by condition) and honors saved point size, field color and legend settings. Figure files record their renderer and code identity. Reproduction of historical presentation requires its recorded code version.

NCL object detector 3.0.0: see [the versioned compartment definition](nucleolar-compartments.md#ncl-object-protocol-300-2026-10-08). It uses local enrichment, complete compact-object envelopes and adopted-parent containment; historical recipes are not reinterpreted.

### Optional Cellpose candidates, protocol 4.0.0

The offline `cellpose-sam/4.0.0` adapter pins Cellpose 4.2.1.1 and the official
`cpsam_v2` weights by immutable revision and SHA256, separately from Fiji and the
application Python runtime. StarDist remains the nuclear detector. A researcher
explicitly chooses the defining NCL or cell stain and the Cellpose algorithm.
Changing an unrelated setting never upgrades a historical detector.

Percentile normalization and optional diameter resampling operate on a detection
copy only. Original-coordinate unsigned integer labels are authoritative;
original pixels determine area, mean and integrated intensity. A nucleolar
candidate must be wholly inside exactly one adopted nucleus. Crossing, exterior
and boundary-truncated candidates remain in review provenance and do not become
completed nucleoli by clipping. Nuclear labels and manual edits are preserved.
Nucleoplasm is derived from the adopted nucleus minus adopted nucleolar unions.

Cell recipe 1.8.0 saves separate cell ROI candidates. Optional nuclear association
records every overlap; it does not impose one cell per nucleus, infer cell
boundaries from DAPI, or establish a negative-cell denominator from GFP alone.
The existing object-level GFP selection and original-pixel measurement paths
consume these cell ROI masks. Saved masks, rather than a future model run,
provide measurement replay.

The model is a general segmentation model, not a trained nucleolus classifier.
Applicability remains an image-review question; successful execution and nuclear
containment do not prove biological identity. Local CPU jobs load the model in
their isolated process; the remote CUDA service reuses the loaded network within
its process, keyed by model path and device. Both use the official `cpsam_v2`
weights with Cellpose 4.2.1.1 in the default runtime manifest. Cytellect also
publishes NCL-specific fine-tuned checkpoints; their identities and adoption
records are documented in the [model strategy](segmentation-models.ja.md).
The NCL protocol version identifies preprocessing and refinement separately
from the model checkpoint. The runner
accepts a 2D uint8/uint16 plane and uses `do_3D=False`.
The [adapter record](../engines/cellpose/README.md) documents model,
dependency and licence provenance; the [model strategy](segmentation-models.ja.md)
defines the planned volumetric pipeline. Model and runtime acquisition occurs only in
explicit setup/build, with a reusable cache, never in image jobs.

### NCL Cellpose detection copy, protocol 4.1.0

Saved `cellpose-sam-ncl/4.1.0` selections use the same
fixed model and dependencies. The selected NCL plane is converted to float32,
Gaussian-smoothed (default sigma 0.9 original pixels), and subjected to grayscale
opening with a Euclidean disk (default radius 10 original pixels, reflect boundary
mode). The nonnegative difference from this local background is passed to the
model through its official percentile normalization (default 1 and 99). No
display LUT, color, nuclear zeroing, image-size scaling or thresholded label mask
is supplied as the detection input. Parameters are saved with the detector.

Original pixels still provide measurement values. Original-coordinate candidates
are bound to adopted StarDist nuclei by the containment policy above. This new
protocol does not reinterpret saved raw-input `cellpose-sam/4.0.0` results or the
separate cell ROI recipe. A successful segmentation still requires researcher
review; it does not independently establish nucleolar identity.


### Parent-conditioned NCL Cellpose protocol 4.2.0

The `cellpose-sam-ncl-parent/4.2.0` protocol introduced parent-conditioned inference.
The unchanged original plane is Gaussian-smoothed (0.9 original px) before any
parent restriction. For each adopted StarDist nucleus, subtract its 75th
intensity percentile, keep positive signal only within that parent, and normalize
a padded (32 px) crop using the pinned official Cellpose 1/99 percentile transform.
An explicit diameter overrides the default, which is 0.25 times that adopted
nucleus's equivalent diameter. This is an empirical, recorded model scale prior;
it is neither an image-dimension conversion nor a claim that nucleolar size is
biologically fixed. Display colour, LUT and zoom cannot change these inputs.

Original-minus-smoothed residuals in the lower nuclear intensity range provide
a robust noise estimate (1.4826 MAD, floor half an input intensity code unit).
Parent signal excess and individual candidate original-pixel enrichment must
meet the recorded minimum signal/noise ratio (5). Local background is the mean
of available pixels in an 8 px annulus inside the same parent and outside model
candidates. Insufficient parent signal is indeterminate, not zero nucleoli.
Disconnected model components receive distinct IDs and must each satisfy
minimum area. Cross-parent and boundary-touching objects are rejected whole,
never clipped. No nucleus-size, dark-hole or top-percentile mask replaces an
absent candidate.

Compartment protocol 1.1.0 retains valid individual candidates when another
object requires boundary review. That parent's nucleoplasm/complement remains
missing; it is not treated as a complete nucleolar union for ratios. Researcher
adoption resolves the candidate set explicitly. Complete eligible parents use
the union of adopted children and parent-minus-union, with original-pixel
measurements. Per-parent crop, background, diameter, normalization and signal
quality are retained alongside original and parent-mask hashes.

Protocols 3.0.0, 4.0.0 and 4.1.0 keep their historical semantics and replay.
Existing masks, including manual edits, are not silently upgraded. Private real
image validation is outside Git/CI; runtime/contract checks are not a claim of
general biological segmentation accuracy. Cellpose-SAM is not a nucleolus-specific
classifier, and NCL redistribution can change marker-defined candidates.


Protocol 4.2.1 preserves the 4.2.0
parent-conditioned inference settings and adds
whole-instance nuclear rejection after inference. A candidate covering more
than `maximum_nuclear_coverage` (default 0.5) of an adopted StarDist nucleus,
with at least 0.9 parent purity, is removed as a nuclear-scale candidate. The
original raw candidate artifact and rejection measurements are retained.
Nuclear pixels are never subtracted from nucleolar masks. A parent containing
only rejected nuclear-scale candidates is indeterminate, not a measured zero.
Stored 4.2.0 recipes skip this filter and retain their original meaning.

### Conservative NCL signal support, protocol 4.3.0

New explicit NCL Cellpose selections use 4.3.0. The pinned model, parent-conditioned
inference and whole-instance rejection from 4.2.1 are unchanged. After binding
model candidates to adopted StarDist nuclei, refinement 1.0.0 smooths the full
original NCL plane with Gaussian sigma 0.9 px before restricting to a parent.
Within each parent, the upper threshold of three-class Multi-Otsu defines signal
support; disk closing (radius 2 px) and hole filling operate within that parent.
Eight-connected components are divided by negative-distance watershed with
h-maxima markers at max(1 px, 0.15 times the component's maximum distance).

A support segment must overlap at least half of an existing model anchor, avoid
the parent boundary (four-connected erosion), occupy no more than half the parent
and have a greater original-pixel mean than the local background ring. The ring
is eight iterations of four-connected dilation, excluding support and nuclear
exterior. The parent crop has 24 px padding. These are versioned original-pixel
operations, independent of image dimensions, display zoom or LUT.

Matching segments join/extend the original anchors conservatively. Unmatched
anchors retain their original pixels; support alone cannot introduce a new object.
Connected supported fragments share one object, while disconnected final pieces
receive separate IDs. Raw model labels, bound anchors, support labels, parent
identity and source-object lineage are retained with hashes. Parent review,
no-candidate and indeterminate evidence is preserved. Unsupported parents are
not made into whole-nucleus nucleolar masks or measured zeros.

Measurements use unchanged original pixels and the final integer labels. Existing
4.0.0, 4.1.0, 4.2.0 and 4.2.1 recipes replay unchanged; new candidates do not
replace researcher-adopted or corrected masks. Local private real-image acceptance
compares complete label regions with the approved trial, independently checks
original-pixel measurements, and is distinct from general biological validation.

## Group comparison contracts (2026-10-25)

The group-comparison workflow ([goals](drafts/group-comparison/goals.md),
[requirements](drafts/group-comparison/requirements.md)) adds the contracts below.
They are additive: existing selections retain their request/result serialization
and measurement/figure definitions. Saved workspaces, statistics, figures and
public-demo recordings replay under their original versions. The new observation sources and estimates are
accepted by the common-statistics comparison endpoint (two-screen comparisons).
Field-summary 1.0.0 and compartment-summary 1.1.0 are also accepted by the
descriptive endpoint (one-screen descriptions); comparison estimates remain comparison-only.

### Version and compatibility table

| Contract | Version | Status | Compatibility |
|---|---|---|---|
| Analysis spec `experiment` ([experiment design](#experiment-design-200-2026-12-25)) | 2.0.0 | Accepted by `PUT /v1/workspaces/{wid}/analysis-spec` and by the live comparison; cohorts without `metadata` read it. Up to 100 groups, a further difference, animals, images without a place | 1.0.0 and 1.1.0 documents and their bytes unchanged; not yet written by the workspace |
| Analysis spec `experiment` (experiment design, declared strata) | 1.1.0 | Accepted by `PUT /v1/workspaces/{wid}/analysis-spec`; cohorts, descriptions and comparisons read one declared stratum | 1.0.0 documents and their bytes unchanged; results gain `stratum` only for stratified cohorts |
| Analysis spec `experiment` (experiment design) | 1.0.0 | Accepted by `PUT /v1/workspaces/{wid}/analysis-spec` | Optional key; specs saved without it read back with `experiment: null` |
| Field-summary selection (`source: "field-summary"`) | 1.0.0 | Comparisons and per-field descriptions: `nucleus_count`, `nucleus_density_per_mm2` (`field_summary_source.py`). Positivity metrics refused (`field_summary_positivity_not_connected`) | New source; existing sources unchanged |
| Compartment-summary selection | 1.1.0 | Comparisons and per-field descriptions (`compartment_observations.py`; eccentricity from the adopted masks, `nucleolar_shape.py`) | 1.0.0 requests (with or without `version`) and results unchanged |
| Nucleus table | `nucleus-table/1.1.0` | Read-only `GET /v1/revisions/{rid}/nucleus-table` and its CSV/JSON ZIP, shown beside the nuclei on screen (candidates or adopted) | 1.1.0 also gives the values of nucleoli not adopted yet, named as candidates; the values of adopted nucleoli, saved measurements, masks and results are unchanged |
| Common-statistics comparison; association | 2.1.0; 1.2.0 | `acquisition_review.basis: "file-records"`, `design.runs`; no confirmations ([Acquisition records](#acquisition-records-100)) | 2.0.0, 1.0.0 and 1.1.0 requests and results unchanged and still accepted |
| Common-statistics comparison | 3.0.0 | One value for each experiment or animal, the test from their shape ([Group comparison 3.0.0](#group-comparison-300-2026-12-25)); accepted by the endpoint, not yet used by the workspace | 1.0.0 and 2.x requests and results unchanged and still accepted |
| Live comparison | `POST /v1/workspaces/{wid}/live-comparison` | Comparison 3.0.0 of an [experiment 2.0.0](#experiment-design-200-2026-12-25) as the screen has it, over the results it is given, answered in the same request; the same numbers as a saved comparison, without its ledgers. No result is stored. While only the limit between positive and negative nuclei moves, nothing is read again (15,000 nuclei: 0.1 s). Compared are the images that were detected with the same settings and measured in the same way as most, their colours said to show the same; the others are named (`measured_otherwise`), as are those without values (`without_result`). Measures that need the outlines (nuclear shape, nuclei chosen by a gate) and everything inside the nuclei (nucleoli, nucleoplasm) are left to the statistics job (`live_comparison_unsupported` stands in the place of their answer; the others are answered) | New route |
| Acquisition record | `acquisition-record/1.0.0` | Additive `image_info.acquisition`; `GET /v1/workspaces/{wid}/acquisition` | Not part of an image's identity; absent in earlier snapshots. `digital_gain`, `light_power`, `pinhole_um` and `scanned` are left out where they are not known, as in every record before 2026-12-25 |
| Comparison estimates | `comparison-estimates/1.0.0` | Opt-in `estimates` on common-statistics 2.x comparisons with one contrast | Absent from historical requests and results |
| Unresolved-nucleoli policy | `unresolved-as-missing/1.0.0` | Opt-in `compartment_missing` on cohorts and reviews of nucleolar/nucleoplasm revisions; comparisons and descriptions | Absent from historical requests, review records and results; without it every parent must be a candidate |
| Raw measurement with the [background level](#background-level-200-2026-12-25) | Policy 1.3.0 (`raw_intensity`), protocol 3.0.0; `cytellect-background-level` 2.0.0 | New analyses: the values of policy 1.1.0 with the level of every colour beside them (`background_level.py`) | Policy 1.1.0 unchanged and still accepted; an analysis that began with it keeps it. Measurement protocol 4.0.0 and its background 1.0.0 unchanged |
| Raw measurement with [the ring around a nucleus](#the-ring-around-a-nucleus-100-2026-12-26) | Policy 1.4.0 (`raw_intensity`), protocol 3.0.0; `stain-ring/1.0.0` | New analyses that the server plans, region set `nuclei` | Policies 1.1.0 and 1.3.0 unchanged and still accepted; an analysis that began with one keeps it and has no rings |
| [Positive nuclei by settings](#positive-nuclei-110-one-limit-for-images-that-were-taken-alike-2026-12-26), [the place of a stain](#the-place-of-a-stain-100-2026-12-26) | `positive-nuclei/1.1.0`, `stain-place/1.0.0` | The calculation (`positive_nuclei.py`, `stain_place.py`); no request can ask for them yet | Positive nuclei 1.0.0 unchanged |
| [How brightness is decided](#how-brightness-is-decided-100-2026-12-25) | `brightness/1.0.0` | Every brightness of a comparison 3.0.0, and the brightness by which it judges nuclei (`experiment_comparison_brightness.py`) | Comparisons 1.0.0 and 2.x and descriptions show the values that were measured |
| [Positive nuclei](#positive-nuclei-100-2026-12-25) | `positive-nuclei/1.0.0` | A `positivity` of `positive_fraction` and `positive_count` (`gate_protocol`, `channel_id`, `shift`) in a comparison 3.0.0 and its live answer (`experiment_comparison_positive.py`) | GFP and channel gates unchanged; other requests refuse it (`positive_nuclei_comparison_3_required`) |
| Region comparison 1.0.0, common statistics 2.0.0, statistics 1.2.3, figure policies | unchanged | Implemented | Replayed with their original definitions |

### Descriptive observation-source extension

Descriptive 1.0.0 retains its existing per-field medians, linearly interpolated
quartiles, exclusion and missingness ledger, without inference or an independence
claim. Only its independently versioned observation sources are extended; existing
requests and result bytes retain their previous serialization and definitions.
Field-summary 1.0.0 uses `prepare_field_summary_observations`: one value and one
plotted point per measured field, including a measured zero-nucleus field.
Uncalibrated density is missing; explicitly excluded and failed fields follow the
same source rules as comparisons. The redundant within-field median marker is
omitted for this new source. Compartment-summary 1.1.0 uses the shared compartment
adapter and the adopted-mask shape loader: one value per nucleus, with nuclei
without an adopted nucleolus missing, never zero. These selections require reviewed
sources and do not enable automatic previews. The 1.1.0 API/worker uses the same
`assert_complete_compartments` admission check as comparisons: unresolved nuclear
compartments must be resolved or explicitly excluded before queuing; the shared
observation adapter still preserves missingness reasons. Historical 1.0.0
admission behavior is unchanged. The existing figure versions retain
their historical output for previously supported selections.

### Experiment design 1.0.0

A design records what the researcher chose: `layout` (`single`: one group
described; `pair`: two groups compared), the groups (1 or 2), the control group
(optional: without one the groups keep their order), the runs, each field's group,
run and optional sample (coverslip or well), and how the cells of the runs were prepared (`run_preparation`,
added 2026-12-22 for genellect/cytellect#337): `separate`, `shared` (the runs divided the same cells) or `unknown`.
`independence_confirmed` stays the answer earlier versions read: it is true exactly for `separate`, and a design saved
with it true and no `run_preparation` reads as `separate`. `run_preparation` and the acquisition statement of 2026-11-21
(`acquisition_confirmed`, no longer written or needed) are additive: a design saved before them keeps its bytes and its
hash. Group, run and sample labels are at
most 24 characters, without leading or trailing spaces, control characters or the
separator `·`. Dates are ISO `YYYY-MM-DD`. The workspace fills runs and groups from folder names and says so;
how the runs were prepared is never read from file names, folders, dates or plate labels.

Derived per-field metadata (`experiment_design.field_metadata`), used unchanged by
the existing ledgers and the field → sample → unit aggregation (S02):

- condition = group label;
- experimental unit = `run · group` (one unit per run and group, so independent and
  paired designs both validate);
- sample = `run · sample`, or the unit when the run has one sample per group;
- pair = run label for `pair` designs, otherwise none;
- acquisition date = the field's own imaging date, else the run's, else unknown.

`experiment_design.readiness` lists what keeps fields out of a comparison: unassigned
or unknown fields, no runs, a run missing a group and no control. Descriptions never wait for these issues (S09), and
nothing about dates, acquisition or the runs' preparation is listed: the first two are read from the files and the third
is chosen beside the p value. The default pair comparison is paired by run with contrast `[treatment, control]`, so the
reported effect is treatment − control.

### Acquisition records 1.0.0

`acquisition-record/1.0.0` (genellect/cytellect#337, 2026-12-22) reads what a microscope wrote into its file, and the
acquisition date as written, without a time-zone conversion. A value the file does not hold stays missing; nothing is
filled in, and a date never decides whether runs are separate (E-05). Fields registered before it are read from their
stored files once. The record and the pixel size are not part of an image's identity: masks, measurements and hashes
stay as they are.

| Recorded | What it is |
|---|---|
| `exposure_ms` | The exposure of a camera. A scanned image has none: some files write the time of the whole image there |
| `gain` | The gain of a camera (the multiplier of an EMCCD), or the voltage of a photomultiplier, which sets its gain |
| `digital_gain` | What the microscope multiplied the values by after the detector |
| `binning`, `detector` | The pixels of the camera that became one ("2x2"), and the name of the camera or detector |
| `light_power` | The power of the laser or lamp that lit the channel, as the file gives it, mostly in percent |
| `pinhole_um` | The diameter of the pinhole |
| `scanned` | `true`: a laser went over the sample point by point. `false`: a camera took the image at once |
| `objective_na`, `objective_magnification` | Of the whole field |

The rows from `digital_gain` on, but for `binning` and `detector`, are read since 2026-12-25, and since then also from the
files of the makers and not only from OME: CZI, LIF, OIB, OIF, OIR, LSM and ND2 (`open_images.py`). Earlier records lack them
and keep their bytes.

- **Several lasers at once.** The channel was lit by the longest line below the light that its detector lets in (the start of
  its window, or the emission that the file names). Where neither is recorded, the power stays missing.
- **Which detector made which channel.** Leica and Nikon list the detectors that were on. They belong to the channels in their
  order, when there are as many; otherwise their gain and laser stay missing.
- **Nikon (ND2).** The settings come from the text that the microscope writes about each colour; the names that are used in it
  are the same in every language of the program. The general reader (Bio-Formats) gives other numbers. Of five published files
  of scanning microscopes, two had a gain of -1, 0 or 1 and three an exposure of 1 to 4.2 s, the time of the whole image; one
  of a SIM microscope had 3.1 s where the text says 100 ms.
- **Not read:** the speed, averaging and accumulation of a scan, and the offset of a detector.

The values were compared with those of Bio-Formats in the 33 published files (CZI, LIF, LSM, OIR) in which both give some, 344
in all. They agree but for four files. There the record of the file has the value given here, and Bio-Formats has that of
another colour.

A comparison request 2.1.0 (association 1.2.0) names this reading (`acquisition_review: {"basis": "file-records"}`) and
how the runs were prepared (`design.runs`: `separate`, `shared`, `unknown`, `not_stated`), and carries no confirmation.
The fields it uses are compared:

| State | Meaning | Result |
|---|---|---|
| `same` | Every field records the exposure, or of a scanned image the gain or the power of the laser, and nothing that is recorded differs. Numbers within 1% are the same (cameras write 999.992 ms for 1 s), for the gain of a scanned image within 0.1%: it is a voltage, and the signal grows with about its seventh power | As requested |
| `different` | A recorded setting differs | Intensity: the test is withheld and the item, its values and fields are named |
| `partial`, `absent` | Some or all fields lack a record | As requested, with the missing record named |

For intensities the test is also withheld when two compared groups share no acquisition day, or, for paired runs, when
the groups of a run share none: the treatment and the day cannot be told apart. Pixel counts and integrated intensities
withhold it when the pixel sizes differ by more than 0.1%. Areas in µm², shapes and counts read no stain and never wait
for the settings. A withheld test is calculated as a description (`test: "none"`, association `method: "none"`) and the
saved result lists the reasons in `acquisition.test_withheld`. A request for a test with `runs` other than `separate`
is refused (`region_comparison_independent_runs_required`). Two cases still have no comparable value and are refused: µm²
without a pixel size, and images stored with different sample types. Agreement of the records says only that: a stain,
a lamp or a detector can differ without being recorded.

**Pixel size.** The size is read where the program that wrote the file says that it is one: OME (`PhysicalSizeX/Y`), ImageJ
and Fiji (their unit with the resolution; pixels per centimetre where the TIFF says so, as ImageJ2 writes them), MetaMorph and
MetaXpress (their own records). The resolution of a TIFF alone is not one: it is mostly the 72 dpi of a screen or the 300 dpi of
a print. Neither is a value below 1 nm, above 100 µm,
or of exactly such a resolution (300 dpi is 84.67 µm), which Fiji writes when it saves such a file as OME-TIFF. The images of one field, one per stain, have to agree within 0.1%; otherwise none is
used. A size the file records is used as it is (`calibration.source: "file"`), and can be entered or changed for
one field or all (`source: "entered"`) before or after the measurement. An area in µm² is the saved pixel count times the
pixel's area, so nothing is measured again: only the areas in µm² change. A saved result keeps the size it was calculated
with, and a new calculation uses the current one. Requests 1.0.0, 1.1.0 and 2.0.0 and their saved results keep their
statements, meaning and bytes.

### Experiment design 1.1.0: declared strata (2026-11-09)

Version 1.1.0 keeps groups (at most two), runs, samples, independence and the derived
metadata of 1.0.0, and adds what the researcher declares to keep comparisons within
one condition (for example one cell line or one time point):

- `factors`: 1–3 named factors, each with its levels;
- `strata`: each stratum is exactly one level of every factor, with a label; the
  same combination is never declared twice. The list may be empty while the researcher
  is still declaring factors (`experiment_design_no_strata`); no cohort can be made then;
- each field's `stratum_id`, chosen by the researcher. A field without one belongs to
  no stratum (`experiment_design_unstratified_fields`); nothing is inferred from file
  names, dates, folders or values.

1.0.0 documents keep their model and bytes (a document without `version` is 1.0.0).
`experiment_design.readiness` checks a stratified design within each stratum: a run that
appears in a stratum needs both groups there, and an empty stratum is named.

In the workspace, 実験 declares factors, levels and strata (one level of every factor
per stratum) and the stratum of each field. Adding a factor removes the existing strata,
because they no longer name a level of every factor; removing a level, factor or stratum
removes the strata that named it. In each case the affected fields keep their group and
run, become unassigned, and the researcher confirms first, with the number of fields
named. Nothing is reassigned automatically. The 2-screen view pairs only fields of the
selected field's stratum within a run, and an unassigned field is not paired.

Strata are read one at a time (`experiment_strata.py`). A cohort of a stratified design
names one declared stratum and the hash of the saved design
(`stratum: {design_version, design_sha256, stratum_id}`; the API returns
`experiment_sha256` with the saved analysis spec). The API checks it against the saved
design and refuses:

- no stratum (`cohort_stratum_required`);
- a field of another stratum (`cohort_stratum_mixed`);
- a stratum field neither included nor excluded (`cohort_stratum_incomplete`);
- a registered field that has no stratum (unassigned, or absent from the design) and no
  recorded exclusion reason (`cohort_stratum_unassigned`): as in 1.0.0, every registered
  field is either analysed or excluded with a reason before a cohort is made, so leaving
  a field out of every stratum is never a silent exclusion. The workspace does not start
  the calculation until each such field is assigned or excluded;
- metadata other than the design derives, i.e. condition, unit, sample, pair or date
  (`cohort_stratum_metadata_mismatch`);
- a design changed since (`cohort_stratum_design_changed`).

A stratified design always uses such a cohort, even when one field is adopted. The
cohort records the stratum (`stratum-selection/1.0.0`): label, factor levels, design
hash, `declared_stratum_count` (how many strata the saved design declared),
`field_ids` (every field assigned to the stratum), `analysed_field_ids` (the fields
the cohort holds) and `excluded_fields` (assigned fields excluded before analysis, with
the researcher's reason).

Unlike 1.0.0, where descriptions never wait for design issues, a formal (reviewed)
description of a stratified design also needs a stratum cohort: it is refused until the
researcher selects a stratum and every field has a stratum or a recorded exclusion. Only
the automatic preview below is exempt.

For a stratified design, descriptions, common statistics and region comparisons (API
and worker) re-check the source against the saved design and refuse:

- a source without a stratum record (`comparison_stratum_required`);
- unassigned fields (`comparison_stratum_unassigned`);
- fields of more than one stratum, or other than the analysed fields
  (`comparison_stratum_mixed`);
- a changed design (`comparison_stratum_design_changed`);
- field metadata other than the design derives, including a metadata edit of a child
  revision (`comparison_stratum_metadata_mismatch`).

Region comparison 1.0.0 predates strata and is refused for a stratified design
(`comparison_stratum_legacy_unsupported`); common statistics 2.0.0 is used instead.
An automatic (unreviewed) description preview of a stratified design describes one
field or fields of one declared stratum; a source holding fields of several strata or
unassigned fields is refused at the API and in the worker (`comparison_stratum_mixed`,
`comparison_stratum_unassigned`). A preview records no stratum and is not a formal result.
Labels containing control characters or a lone surrogate are refused when the design is
parsed, before its hash is computed.

Results, Methods and replay keep the record. Methods state the stratum, its levels and
the design hash, and the counts of assigned, analysed and excluded fields: "The
researcher assigned N fields to this declared stratum; M were analysed and K were
excluded before analysis with recorded reasons. Only fields of this stratum were used.
Other strata were neither pooled with it nor compared, and the stratum was not modelled
as a factor. The saved design declared S strata. Each stratum is analysed separately:
multiplicity is controlled within this stratum's comparison family only, and p-values
are not adjusted for analyses of the other declared strata."

Each stratum's comparisons form their own Holm family. Nothing adjusts for the number of
declared strata, so the count is recorded with every result and shown beside the stratum
choice: a reader can see how many per-stratum analyses were possible, and a stratum
reported alone is not evidence that the other strata were examined and agreed.

Strata are never pooled, compared with each other or modelled as a factor. The
workspace binds the selected stratum and the design hash into the identities of channel
classifications, cohorts and results, so changing either makes them stale instead of
reusing them; a channel gate's digest recomputed over another stratum's fields does not
match. Unstratified designs and earlier results are unchanged.

### Experiment design 2.0.0 (2026-12-25)

What the folders and names of the images say, corrected by the researcher (owner decision 2026-12-25,
[design](drafts/researcher-flow/plan.md) §4.1). Code: `experiment_layout.py`. Designs of 1.0.0 and 1.1.0 keep their model,
their bytes and their comparisons; the workspace does not write 2.0.0 yet.

A design holds up to 100 groups in the order of the figure, the control if there is one, one further difference with its
levels (a cell line, a genotype, a time), the runs or the animals (`unit` says which of them n counts), and the place of
every image: its group, its level and its run or animal, each of them empty where nothing says it. Every name keeps where it was
read (`read_from`: a folder, a part of the name, a pasted table). Labels are at most 80 characters. Nothing is attested, and an
incomplete design is saved like any other.

What a comparison 3.0.0 makes of it (`field_metadata`, `comparison_of`), the same for the screen, a cohort and a saved result:

- **condition** = the group; with a further difference, the level and the group (`HeLa · Drug`). An image without its group, or
  without its level where others have one, is not compared. Levels are never averaged over. What no image has yet does not count:
  a further difference without any level is left out, levels alone are the groups, and while neither is known all images are one
  group (`All images`) in which the runs or animals are counted all the same.
- **experimental unit** = the run or the animal. Animals that have the same name in different groups are different animals and
  carry the name of the group as well (the first of several, with the number of the others: `1 · WT +1`), and that of the level
  where they are numbered anew in every level too (`1 · HeLa · Drug`). A name that would exceed 190 characters with its level
  gets a number instead.
- **pair**: a run always matches its groups. An animal does only when it holds several of them (two sides, before and after).
- **contrasts**, unless the researcher chooses them: every group against the control; with a further difference, within each
  level. Two groups without a control are compared with each other in their order.

Names are compared in Unicode form NFC: a folder of a Mac and one of Windows that look alike are one group.

`POST /v1/workspaces/{wid}/region-cohorts` without `metadata` takes the groups and experiments of the saved design 2.0.0, so
a browser never derives them. The request names the design that the figure was shown with (`experiment_sha256`, from the answer
of the live comparison); another one, saved meanwhile in another window, is refused with `cohort_experiment_changed`.

### Field-summary selection 1.0.0

One observation per field, computed from the adopted, non-excluded regions of the
selected nuclear region set (`field_summary.field_summary_values`):

- `nucleus_count`: the number of adopted nuclei, including nuclei touching the
  image border; `border_count` reports how many touch it. A measured field with no
  regions is an observed zero, not a missing value.
- `nucleus_density_per_mm2`: `nucleus_count / (rows × columns × s² × 10⁻⁶)` with
  the square pixel size `s` in µm; missing (`calibration_unknown`)
  without calibration.
- `positive_count` and `positive_fraction`: nuclei classified positive by the
  recorded nucleus gate on the judged channel: `gfp-gate/2.0.0` negative-control or
  `gfp-gate/3.0.0` manual/batch Otsu (`keep: "positive"` only), or the channel-neutral
  gate below (either `keep`; the fraction is read before the subset is selected). The
  denominator of the fraction is the number of nuclei with a gate value
  (`evaluable_count`); the total and the non-evaluable count are reported. No
  evaluable nucleus → both the fraction and the positive count are missing
  (`no_evaluable_nuclei`), never zero (owner's decision, 2026-11-10).
- Failed and explicitly excluded fields are not observations (`field_failed`,
  `field_excluded`) and stay in the comparison ledger; their counts are unknown
  (`null`), not zero.
- `evaluable_count` and `positive_count` are reported only for `positive_*`
  selections (otherwise `null`). `excluded_region_count` is the number of the
  field's explicitly excluded regions, which are never counted as nuclei.
- `field_area_mm2` is reported whenever the pixel size is known.
- Aggregation is unchanged: the single field value is the field summary, then the
  sample mean and the unit mean. The count is a count of imaged nuclei, not a
  viability or proliferation measure, and it depends on field selection.
- Only nuclear region sets are counted: StarDist nuclei or researcher-supplied
  (manual/imported) regions. Positive regions, nuclear compartments and Cellpose
  cells are refused (`field_summary_nuclear_source_required`).
- Acquisition review follows pixel area: equal spatial sampling must be confirmed
  and all compared fields must share one calibration, because the count depends on
  the imaged area and resolution.
- Field positivity review: `positive_count` and `positive_fraction` are decided by an
  intensity threshold, so they are reviewed as intensity outcomes of the judged
  channel as well: every compared field needs an acquisition date, the judged
  channel has one dtype, and a contrast whose groups share no acquisition batch is
  refused (`region_comparison_condition_batch_confounded`), exactly as for a mean
  intensity. A per-date threshold does not remove this confound.
- A threshold that no designated negative control fixed (manual, Otsu; legacy
  `gfp-gate/3.0.0`) is exploratory and can be moved after the values are seen. With
  such a gate the positive count and fraction are described only in comparisons 1.x
  and 2.x ([3.0.0](#group-comparison-300-2026-12-25) tests them and says how the
  threshold was set): a comparison
  must use `test: "none"` (unit values and differences, no test, p-value or
  interval); any test is refused
  (`field_positivity_exploratory_threshold_descriptive_only`). Tests require the
  negative-control gate. Whether the control is biologically suitable remains the
  researcher's judgement.

### Compartment-summary selection 1.1.0

Adds to the 1.0.0 metrics, for nuclei with at least one adopted nucleolus
(candidate-free nuclei are missing with `no_nucleolus`, never zero):

- `nucleolar_area_px`, `nucleolar_area_um2`: pixel area of the nucleolar union of
  the nucleus (calibration required for µm²).
- `nucleolar_eccentricity` (`nucleolar_shape.nucleolar_eccentricity`): for each
  nucleolar object of the nucleus, `e = sqrt(1 − λmin / λmax)`, where λ are the
  eigenvalues of the population covariance of the object's pixel-centre
  coordinates (equal to scikit-image `regionprops` eccentricity). A one-pixel
  object (`λmax = 0`) is not measured; a one-pixel-wide line has `e = 1`. The nucleus value is the area-weighted mean of its measured objects;
  if none is measurable it is missing (`degenerate_objects`). Larger values mean
  more elongated nucleoli; rounder nucleoli have smaller values.
- Eccentricity is computed when the comparison runs, from each field's adopted
  nuclear mask (with its exclusions) and adopted nucleolar mask, the same inputs as
  the saved summary. Every summarized nucleus must have the same nuclear and
  nucleolar-union pixel areas and nucleolus count in these masks, otherwise the
  comparison is refused (`compartment_summary_shape_mismatch`).
- `nucleolar_area_um2` needs a confirmed calibration (`compartment_summary_calibration_required`);
  area and eccentricity follow the pixel-area acquisition review (equal sampling,
  one calibration), µm² the calibrated-area review.
- `largest_nucleolus_fraction` (added 2026-11-21, genellect/cytellect#257 A-3; earlier 1.1.0 requests are unchanged):
  pixel area of the nucleus's largest adopted nucleolus / summed pixel area of its adopted nucleoli, the
  `largest_nucleolus_fraction` of nucleus table 1.0.0. It is read from the same bound masks as eccentricity (every
  object counts, one-pixel objects included), is in [1/n, 1] for n nucleoli, and is compared as a difference in
  percentage points. It follows the pixel-area acquisition review.

### Per-nucleus features 1.0.0 (2026-11-21)

`nuclear-features/1.0.0` (`nuclear_features.py`) gives per-nucleus values of StarDist nuclear region sets only
(`region_set.source = stardist_nuclear`, selection `region_set_id = nuclei`); a request on nucleoli, nucleoplasm, cells
or another source is refused (`nuclear_features_nuclei_only`). Nucleolar shape per nucleolus failed decision 4
([public check](public-nucleolar-shape-validation.md)) and is read through the per-nucleus summaries above. Values are
recomputed when statistics run from each field's adopted, hash-checked labels and bound to the measured nuclei by
region identity and pixel area; nothing is stored in the measurement table.

- Shape (region selection metrics `solidity`, `axis_ratio`, `eccentricity` and, from 2026-12-21, `circularity` (see
  Circularity below); any measurement mode; no channel):
  solidity = pixel area / convex-hull pixel area; axis ratio = major / minor axis of the ellipse with the nucleus's
  second moments; eccentricity = `sqrt(1 − λmin/λmax)` of its pixel-centre covariance (scikit-image `regionprops`).
  A nucleus touching the image border (`touches_border`), below 96 px (`below_minimum_area`; set from the
  digitisation error of public nucleus masks in genellect/cytellect#258) or with a zero minor axis (`degenerate`) has
  no value and keeps its reason; it still counts in nucleus numbers and areas. Shape is compared as a difference,
  needs the spatial-sampling review and one calibration, and is 2D, not a volume or sphericity.
- Signal (computed by the shared implementation; **not offered as statistics metrics**): on the corrected pixels
  `I − b` of one channel (`b` = the field's automatic background candidate median, measurement protocol 4.0.0), the
  pixel CV (population SD / mean, no smoothing, epsilon or clipping; the raw CV, corrected mean and SD kept beside
  it) and the positive-area fraction (corrected pixels strictly above Otsu's threshold, 256 bins, of the corrected
  pixels of every measurable, not excluded nucleus of the same acquisition date / nucleus pixels). A nucleus has no
  signal value when the background was not established, it touches the border, any pixel is at the acquisition
  limit (else the storage maximum), its corrected mean is not positive, or its corrected mean is below
  `MINIMUM_SIGNAL_TO_BACKGROUND` = 1 times the background spread (1.4826 × MAD of the recomputed background pixels,
  whose mask and median must equal the saved provenance; the Signal QC 1.0.0 ratio). Both failed the public check
  for every stain ([record](public-nuclear-signal-validation.md)): the measurable fraction differed between
  treatment conditions, mainly through saturated NPM1 and border-touching nuclei. Region selections and
  `require_region_metric` refuse `cv_corrected` and `positive_area_fraction`.

### Circularity (2026-12-21)

Researchers read roundness as circularity, so the nucleus and its nucleoli have one (`shape_circularity.py`):
`4π·A / P²`, clipped to 1 (1 = circle; smaller = elongated or a more complex outline). `A` is the object's pixel
count. `P` is the length of its outer outline traced at sub-pixel precision (marching squares at the half level of the
binary mask) and smoothed along the outline by a Gaussian whose standard deviation is 0.1 of the object's equivalent
radius `sqrt(A/π)`, so the definition is the same at any pixel size. Pixel values are never read.

- Nuclear `circularity` is a nuclear-features shape metric (statistics, nuclei only), with the same exclusions as the
  other shapes: border-touching, below 96 px or degenerate nuclei have no value and keep their reason. It is compared
  as a difference. The protocol label stays `nuclear-features/1.0.0` so that saved records remain readable.
- `nucleolar_circularity` (compartment-summary selection 1.1.0, as eccentricity, and the nucleus table) is the
  area-weighted mean over the nucleus's adopted nucleoli of 64 px or more. A nucleus whose nucleoli are all smaller has
  no value (`nucleoli_below_minimum_area`); it is never zero. The nucleus table carries it (with its reason) in the
  tables computed since; tables saved before have no such field and show no column.
- Why this perimeter (checked on the public nucleus and nucleolus masks of the demo seed, DS6a and JUMP, 4,125 nuclei
  and 969 nucleoli; keep every second pixel and compare, 90th percentile of |Δ| by area bin): the pixel-edge
  perimeter (scikit-image `perimeter` / `perimeter_crofton`) gave 0.03–0.07 for nuclei of 96–1,536 px but 0.16–0.17
  for larger nuclei, whose outline staircase lengthens the perimeter; the smoothed outline gave 0.07 (96–384 px),
  0.034 (384–1,536 px) and 0.009 or less (larger). For nucleoli it gave 0.49 (16–32 px), 0.20 (32–64 px) and 0.05–0.10
  (64 px or more), so nucleoli below 64 px are left out. A smoothing fixed in pixels instead (1 or 2 px) changed with the
  resolution (up to 0.13 for nuclei). The check is a digitisation check on masks, not a re-detection at another
  resolution; nucleolar shape per nucleolus did not pass the re-detection check of
  [the public validation](public-nucleolar-shape-validation.md), so nucleolar circularity, like eccentricity, is read as
  a per-nucleus summary.

### Primary outcome declaration 1.0.0 (2026-11-21)

The analysis spec may hold `primary_outcome` (metric, region set, channel) declared before results are read
(genellect/cytellect#257 RP-04). The server sets `declared_at` from its own clock; it is kept while the declared
measure is unchanged and renewed when it changes, so a client cannot backdate it. Every job in the job list carries
`calculated_at`: a statistics job's creation time, and for a figure re-render the creation time of the statistics job
it re-draws (followed through re-renders of re-renders), never the re-render's own time. A result is marked primary
only when it is the declared measure and `calculated_at > declared_at`; a result without a recorded time, or any other
measure, is exploratory. When any result of the declared measure was calculated at or before `declared_at` (or has no
recorded time), the declaration came after that result was seen, and every result of that measure is exploratory,
also one calculated again after the declaration. Nothing is marked without a declaration. The declaration changes no value or test.
It also changes no detection or measurement: a workspace run's candidates are adopted and recovered after a reload
(`spec_current` in the run list) when the saved spec agrees with the run's snapshot in content apart from
`primary_outcome`. A difference in any other item of the spec refuses them (`analysis_spec_changed`), as before; content
decides, not the spec version. (2026-12-21, plan §13.14 of fast and intuitive analysis) A later run reuses one step of an
earlier run when that step finished and its own request is the same: the recipe with its parent revisions, the measurement
policy, the backgrounds and the field's channel assignments, under the same selection snapshot. A step
finished in a run that later failed or was cancelled counts. When only the channel assignments changed since, the step
keeps the mask and measures it again; the new revision records what changed (`channel_annotation_edit`, and
`calibration_edit` when the field's pixel size had changed too, with the operations `channel_annotation` and
`calibration` in the provenance history). A changed pixel size alone measures nothing again: the areas in µm² are read
with the field's current size (Acquisition records). Items of
the spec the step does not read (such as the nucleolar settings, for a nuclear step) no longer prevent the reuse, since
the step's result would be the same.

### Nucleus table 1.1.0 (1.0.0: 2026-11-09; 1.1.0: 2026-12-22)

`GET /v1/revisions/{rid}/nucleus-table?field_id=…[&nucleolar_revision_id=…]`
(`nucleus_table.py`) returns one row per nucleus of a nuclear revision, so a
researcher reads each nucleus's size, nuclear-stain signal, every stain's signal
and its nucleoli together, and opens the nucleus on the image from its row.
`GET /v1/revisions/{rid}/nucleus-table.zip` returns the same table as
`nucleus-table.csv` (one row per nucleus), `columns.csv` (unit and definition of
every column) and the authoritative `nucleus-table.json`. Text cells that a
spreadsheet would read as a formula are prefixed with an apostrophe in the CSV.
The saved files name the stain of every channel column on their own: the table
records each channel's ID, recorded label, stain and role (`channels`), the CSV
repeats them as `<channel>__label` and `<channel>__stain`, and `columns.csv` gives
`channel_id`, `channel_label` and `stain` beside each channel column's definition.
A stain that was not recorded stays empty, never guessed. The table covers one
field; it does not carry the field's display name or its group, run and condition.

- Nuclei are only a revision detected with the nuclear-stain recipe
  (`source: "stardist_nuclear"` with a defining channel); any other region set is
  refused (`nucleus_table_nuclear_source_required`) and never returned as nuclei or
  DNA signal. Rows are bound to the saved nuclear labels by nucleus label
  (`region_id`), never by order or position. The labels must match the saved mask
  hash (`nucleus_table_mask_mismatch`) and every label must have saved rows
  (`nucleus_table_region_mismatch`).
- Nucleus area, raw and background-corrected mean and integrated intensity,
  saturation fractions and their missing reasons are the nuclear revision's saved
  measurement rows (any region protocol), copied unchanged; pixels are not read
  again. The defining channel is marked `nuclear_stain`: its integrated signal is a
  relative DNA-stain signal, comparable only under the same stain, linear range and
  acquisition, not a DNA amount or ploidy. Values are not divided by nuclear area or
  DNA signal. Each channel's background is recorded with the table and in the CSV
  (`background_source`: `confirmed_roi`, `automatic_candidate` (protocol 4.0.0, not
  confirmed by a person) or `not_established`; `background_confirmed`; the subtracted
  `background_median`), so corrected values from an unconfirmed automatic background are
  never read as ROI-corrected.
- A nucleolar revision must be built on this nuclear revision (`compartment:
  "nucleoli"`, the same `nuclear_revision_id`, otherwise
  `nucleus_table_nucleolar_source_invalid`) and its provenance must pin these saved
  nuclei and their mask hash (`nucleus_table_nucleolar_source_mismatch`).
- A nucleus's nucleoli are `measured` when the nucleus has at least one nucleolus that
  remains after the researcher's object exclusions, and **confirmed** when the nucleolar
  revision is also the field's adopted one (`nucleolar_source.adopted`; the CSV repeats it on
  every row as `nucleolar_adopted`). Until then the same values are **candidates** (1.1.0, owner
  decision 2026-12-22; 1.0.0 withheld them as `nucleolar_revision_not_adopted`): the workspace
  names them as candidates, adopting the revision changes none of them, and statistics use
  adopted nucleoli only. The rule for a nucleus is the one comparisons and
  descriptions use (`compartment_engine.adopted_nucleolar_states`): a nucleolus the
  researcher added, kept or edited counts, whatever the detector recorded. Then the
  table adds object count, union area (px, µm² with a confirmed calibration), union
  area / nuclear area, largest object area / union area, the area-weighted
  eccentricity of compartment-summary 1.1.0 and the number of excluded objects.
- Every other nucleus is `missing`, never zero, with its reason: the detector's
  recorded reason for a nucleus without an adopted nucleolus (`no_candidate` when the
  detector found one but every one was removed or none was recorded, `review_required`,
  `indeterminate`, `processing_failed`, …), `no_adopted_nucleolus` (every adopted
  object excluded) or `nucleolar_field_excluded` (the field is
  excluded in the nucleolar revision). Nucleolar µm² also needs the nucleolar
  revision's calibration to equal the nuclear one; when µm² is absent for confirmed
  nucleoli, `union_area_um2_missing_reason` says why (`calibration_unknown` or
  `calibration_mismatch`). When this field's nucleoli cannot be
  read (not measured, or a damaged mask), the nuclei are still shown and their nucleolar
  values are `not_measured` (`nucleolar_revision_unavailable`). An excluded nucleus, or
  every nucleus of a field excluded in the nuclear revision or on the workspace's
  selection screen, stays in the table with
  `exclusion_scope` (`nucleus` or `field`) and the reason (the nucleus's own, else
  the field's, whole at the selection screen's limit of 300 characters); its nucleolar values are `not_measured` (`nucleus_excluded`), which
  comes before every nucleolar reason. Without a nucleolar revision they are
  `not_measured` (`nucleolar_revision_not_selected`).
- The table records whether the nuclei and the nucleoli are the field's adopted
  revisions (`nuclear_adopted`, `nucleolar_source.adopted`). It is read-only and
  versioned; it adds no comparison or statistics. The workspace shows it beside the
  image of the nuclei with the nucleus ledger (nuclei, excluded, confirmed or candidates,
  missing by reason, nuclei with pixels at the detector's saturation value or, when that
  value is unknown, at the file's maximum, per stain; channels corrected with an
  unconfirmed automatic background), both the absolute
  nucleolar area and its fraction of the nucleus, and saves it as the ZIP above.

Label validation (`masks.validate_labels`) and eccentricity
(`nucleolar_shape.nucleolar_eccentricity`) read each object once from its bounding
box instead of scanning the whole image per object; their definitions, results and
error codes are unchanged (`tests/test_nucleus_table.py` compares the eccentricity
with the per-object full-image definition).

### Comparison estimates 1.0.0

Computed from the independent-unit values of a saved two-group comparison
(`comparison_estimates.comparison_estimates`), always as treatment − control. The
metric's scale (`group_comparison_contracts.metric_scale`) decides what is shown:

| Scale | Metrics | Difference | Ratio |
|---|---|---|---|
| ratio | areas, counts, density, raw mean/median/integrated, nucleolar count and area | in the metric's unit | when every unit value is positive |
| difference | background-corrected intensities, nucleolar eccentricity | in the metric's unit | not shown (`ratio_not_applicable`) |
| fraction | positive fraction, nucleolar area fraction | in percentage points (×100) | not shown |
| log2 | log2 nucleoplasm/nucleolus | in log2 units | not shown |

- Paired t test: difference = mean of per-run differences, 95% t interval with
  n_pairs − 1 degrees of freedom; ratio = `exp(mean(log(t_i / c_i)))` with the 95%
  t interval of the mean log ratio, exponentiated. Fewer than two pairs →
  `too_few_pairs`; zero variance → `zero_variance`.
- Welch t test: difference of group means with the Welch–Satterthwaite interval;
  ratio of geometric means, `exp(mean(log t) − mean(log c))`, with the Welch interval
  on log values. A group with fewer than two units → `too_few_units`.
- Rank tests (Mann–Whitney U, Wilcoxon): no difference or ratio interval
  (`rank_test`); the result keeps the existing rank effect sizes, and paired
  designs list the per-run values and differences descriptively.
- Descriptive comparison (`test: "none"`, used unless the researcher chose that the runs
  were prepared separately, requirements E-05, or when the files' records withhold the test): no difference, ratio or interval
  (`inference_not_requested`); group summaries keep n, mean and SD without an interval;
  paired designs list each run's values and difference. No test or p value exists.
- Any non-positive unit value → ratio missing (`nonpositive_values`).
- Group summaries: n, mean, sample SD and the 95% t interval of each group's unit
  values (`too_few_units` below two units).
- Paired designs list each run's control, treatment, difference and (for the ratio
  scale with positive values) ratio, in the saved pair order.
- For the fraction scale, the saved difference, its interval and each run's
  difference are in percentage points (the fraction difference × 100); unit values
  and group summaries stay fractions. The declared test's own estimate in the
  comparison table keeps the fraction unit.

These are pointwise intervals for one declared contrast. The p value remains the
declared test's; estimates never select or replace a test.

The saved estimates are exported with the common-statistics figure as
`estimates.csv` (difference and ratio with basis or reason), `estimates-groups.csv`
and `estimates-runs.csv`, and stated in its Methods.

### Group comparison 3.0.0 (2026-12-25)

Request and result 3.0.0 of the common-statistics comparison (owner decision 2026-12-25,
[design](drafts/researcher-flow/plan.md) §4.2). The request says what is compared; nothing is attested and no test is
chosen. Results of 1.0.0 and 2.x keep their definitions and values. Code: `experiment_comparison.py` (what is compared with
what, and the arithmetic), `experiment_comparison_images.py` (how the images were taken),
`experiment_comparison_brightness.py` and `experiment_comparison_positive.py` (the values of a stain),
`experiment_comparison_result.py` (from saved measurements), `experiment_comparison_text.py` (words).

**The unit** is the independent experiment or the animal of the [experiment](#experiment-design-200-2026-12-25) (`condition`,
`experimental_unit`; `pair` names an experiment or animal that holds several groups, and all images of one group in it are one
unit, also when only some of them name it and the unit has a name of its own). The same name in two groups without `pair` is two
units. Images that nothing divides are one experiment. An image is not used and is counted (`images_without_unit`) when its
experiment is not named in a group that has named ones, or when it is one of several that its unit is said to be from.

**The value of a unit** is that of all its cells together: the mean of all cells for a size, a shape or a brightness; all
positive nuclei divided by all nuclei that could be judged; all nuclei divided by the whole area imaged, or by the number
of images (an image without any nucleus counts as one with none). Versions 2.x took the median of each field, then the mean
of the fields. A cell cut by the edge of the image is left out of sizes, shapes, integrated brightness, and nucleolar number
and area (its other values are used); the number is kept in `counts[].cut_observations`. Saturated cells stay and are counted
(`selection.saturated_observations`). A unit without any value is named (`units_without_value`).

**What is compared with what** is decided once, in `compare_units`, as one record for every two groups and for all of them
together: over which values, within the units or as independent, or why not at all. The tests, n, the differences, the
percentages, the sentences and what the figure says about the images are read from it.

1. Two groups of which all images were taken alike ("How the images were taken" below) are compared within the units or as
   independent, and their own values decide it. A value says something within units when its unit holds another group too, also a
   third one that joins the two (A shares some units with the control, and B others). They are compared within units when units
   join them, when this sets aside at most one value in five of the two, and when it leaves three values to each (two, where one
   of them has no more than two). Otherwise all their values are compared as independent. No other group takes a comparison
   within units away, nor does a second cell line with units of its own.
2. Where images of the groups were not all taken alike, a comparison stays within the units that hold all of its groups, from
   three such units on and however many values this sets aside: side by side, values of other units could differ by the way in
   which they were taken. Only where fewer units hold the groups are they compared as independent, and named. Two units that hold
   them count where this is not possible with three units in each group, so that a P value from two never changes one from three.
3. Groups that were mostly taken differently are not compared, not through a third group that was taken like both of them
   either, and then there is no test of all groups.
4. The spread is that of the groups compared and of all others with two values or more that were taken exactly like them: in all
   images (1), or in every unit that is compared (2). Of two others that were taken differently from each other neither takes
   part. Within units a set of groups that shares no unit with the two counts as well: with two cell lines, each with units of
   its own, the model falls into two parts, and the residual is that of both. As independent only groups count that are
   independent of each other. Two groups that are compared within units are not, their values move together: the control of one
   line is tested against that of the other with the spread of these two alone, without the drugs. A request for the groups of
   the spread alone gives the same P value, before the adjustment for the number of differences.
5. A P value needs three units in both groups, or two when the researcher asks for it (`p_from: 2`; `p_value.from_two` says
   that this would add one). Asking changes no mean, no estimate and no P value that was there; only the adjustment for the
   number of differences counts the added ones. The test of all groups holds those with three units (where fewer than three
   groups have as many, those with two): within units when every two of them are compared so, as independent when no two of them
   are. Where some are and others are not, as with two cell lines that have units of their own, there is none: whether the
   control of one line equals the drug of the other is a question that nobody asked and that no unit can answer.
6. The line of a group (`means`) is always the plain mean of the values drawn full, and n is their number. These are the values
   that its comparisons rest on; in a group without a comparison all, but those whose unit holds no other group. A difference is
   that of the values that it compares: `mean_b` is the mean of the second group, `mean_a` that of the first (where the two are
   not in the same units, what the model gives the first in those of the second), the estimate is `mean_a` − `mean_b`, and
   `percent_change` is in percent of `mean_b`. Where another
   difference of a group rests on other units, or a unit lacks a group, this is not the distance of the two lines. The legend and
   Methods then say that the difference is that within the units. Where the two lines of a tested difference stand the other way
   round, they say this and why, and its P value or stars never stand on the bracket without the signed difference.

**The test** follows from the number of groups that count for the spread and from whether the units hold several of them, never
from the values:

| Groups | Units hold | Test | Differences |
|---|---|---|---|
| 2 | one group | Welch t | Welch t interval |
| 2 | both groups | paired t | mean of the differences within the units |
| 3 or more | one group | one-way analysis of variance | t tests with its residual |
| 3 or more | several groups | analysis of variance with the units as blocks (randomised block design; least squares for value = group + unit) | t tests with its residual |

- The differences that the request names, or every group against its control, or the two groups there are, are tested; with
  three or more groups also all of them together (F over the residual of every group that counts for the spread,
  `method_settings.residual_groups`). P values of several differences are Holm-adjusted; intervals are those of each difference
  alone.
- Values that the comparison does not use are drawn pale, named with the reason (`units_not_compared`; `compared` in
  `unit_summary`), and are neither in n nor in the mean. `tested` marks the values behind a P value.
- `percent_change` is given for amounts when every value compared is above zero and `mean_b` is larger than the standard
  deviation of its group. A proportion changes in percentage points, and a difference of logarithms is said as a ratio. The text
  names the units that a percentage is of, where the figure shows another mean of that group. A brightness from which no
  background was subtracted holds the background in both means; the axis, the legend and Methods say which one it is. `changes`
  holds the wanted differences also where nothing is tested.
- A group with too few units is always named (`groups_not_tested`, `units_needed`, `one_unit`), before the lines about the
  settings and also where these withhold the P values. A difference without a P value has its reason in
  `method_settings.withheld` (taken differently) or `untested` (too few units hold both, or the values or their changes are all
  the same, also when decimals such as 0.1 are rounded). It never takes the P values of others with it. When nothing can be
  tested the figure is drawn and `p_value.reason` says why.
- The researcher can ask for a spread of its own for every group (`separate-variance`: Welch tests and Welch's analysis of
  variance; paired tests over all units that hold both groups) or for ranks (Mann–Whitney and Kruskal–Wallis; Wilcoxon, and
  Friedman over the units that hold all groups).
- The analyses of variance are calculated with correctly rounded sums and without a library of linear algebra: the same saved
  measurements give the same estimate, standard error and statistic, to the last bit, on every processor. Everything that is
  saved is in the order of the request.

Why one value in five: both ways keep to five false positives in a hundred (4.9 to 5.2% at most), and which one finds more
depends on how much the days differ. `scripts/simulate_group_tests.py` (two groups, 20,000 studies for each line, a
difference of 2.5 times the spread within a day; the part of the studies that finds it within units / as independent):

| Units that hold both / one group | Set aside | Days differ 0.7 times as much as within a day | 1.5 times | 3 times |
|---|---|---|---|---|
| 3 / 1 | 14% | 40% / 51% | 40% / 27% | 40% / 8% |
| 4 / 2 | 20% | 66% / 81% | 66% / 48% | 66% / 12% |
| 3 / 2 | 25% | 40% / 65% | 40% / 34% | 40% / 9% |
| 4 / 4 | 33% | 65% / 90% | 65% / 60% | 65% / 18% |
| 3 / 4 | 40% | 40% / 81% | 40% / 47% | 40% / 14% |

Two cell lines, each with three units of its own that hold the control and the drug (the third table of the script): a
difference of 3 SD in one line is found in 61 of 100 studies, however much the days differ, and in 30 when each line stands alone;
all values as independent find it in 63, 28 and 5 of 100 (days that differ 0.7, 1.5 and 3 times as much as within a day). One
that is not there is found in 4.5 of 100. Between the controls of the two lines a difference that is not there is found in 3.4 to
3.7 of 100; with the spread of all groups it would be up to 7.4 with one drug and 8.9 with three, and a one-way test of all groups
finds one in up to 8.4 (the fourth table).

**A brightness** is measured as it is and compared as [the next section](#how-brightness-is-decided-100-2026-12-25) decides for
all compared images together: above the background of every image, or of none; divided by the exposure where only that differs;
along Z as light per micrometre. The request names the measure (`mean`, `median`, `integrated`) and never the background
(`*_corrected` is refused: `comparison_brightness_named_by_its_measure`). The background of an image is what its table
records: the median of the place that the researcher outlined (protocol 1.0.0), the
[level](#background-level-200-2026-12-25) (policy 1.3.0) or the automatic candidate (4.0.0). `brightness` of the result holds
the decision with the background and the factor of every image, and `observation_ledger` the measured value (`measured`) beside
the compared one (`value`); a value of an image that is not compared has none. The unit is `a.u.`, `a.u. × pixel` for a sum over
a region, and `× µm` behind it for stacks above their background.

**Positive nuclei** (`positive_fraction`, `positive_count` with `positivity: positive-nuclei/1.0.0`) are judged by the mean
brightness inside the nucleus, as it is compared, with one limit for all groups of an experiment
([rule](#positive-nuclei-100-2026-12-25)). `positive` of the result holds the limits, before and after the slider, and the
histograms, `nucleus_ledger` (`positive-nuclei.csv`) every nucleus with its brightness. Nuclei that are excluded or have no
value are not judged.

**How the images were taken.** What the files record is compared for every two groups: for a brightness and for nuclei that
are judged by it, the settings that the decision about the brightness leaves (`settings_left`: an exposure that was made up for
is none of them); for the gates and the ratio of two compartments every recorded setting; the size of a pixel for everything
counted, measured in pixels or read from the outline of a nucleolus; the area that an image shows for a count per image (within
5%). Exactly the images behind their difference are judged: within units those of each unit that holds both groups, as
independent those of all units. Two groups are alike as far as the shares taken in each way overlap; every unit counts the same,
and in it every image. The shares are fractions, so half is half for every number of images.

| The groups were taken | Result |
|---|---|
| alike in every unit, whatever differs from unit to unit | compared, within the units that hold both |
| differently in some units (`settings_differ_in_units`, `pixel_sizes_differ_in_part`) or in part (`settings_differ_in_part`, `pixel_sizes_differ_in_part`), at least half alike | compared, and named; values taken with other settings can be left out (below) |
| mostly differently: less than half alike in every unit that holds both, or over all independent units (`settings_differ`, `pixel_sizes_differ`) | not compared: no P value, no part in the spread or the test of the others |
| in files with different numbers of bits (brightness, and the gates; `storage_differs`) | not compared, and here all images of both groups count: the numbers of an 8-bit and a 16-bit file mean different things, and one mean cannot hold both. Of a stack the type of its planes counts. For nuclei that are judged by their brightness it is one of the settings, because every experiment has its own limit |
| on entirely different days (brightness only, `days_differ`) | compared, and named: the days are often those of different experiments, which the units already are |
| without any record, beside groups that have one (`not_recorded`) | compared, and named |

`acquisition.differences` names the groups (`conditions`) that differ from the largest set of groups that were taken alike (the
set of the control, where there is one), these others, and the units in which they do; also the two groups of every difference
that was asked for, and two further groups that were mostly taken differently. Each entry holds for every one of its groups
against every one of the others. A note is all entries of a kind together; the legend and Methods say every entry.

**Values that were taken with other settings** are marked (`other_settings` in `unit_summary`; drawn hollow) and never left out
by themselves. In an experiment that holds several groups these are the values of both groups that differ there; among animals
that hold one group each, those with an image that was taken in another way than most (every animal counts the same).
`without_other_settings` holds the wanted differences without them, calculated anew. Where two groups were mostly taken
differently, nothing is marked: they are not compared at all.

**About the images themselves** two lines are added. `exported_pictures` counts pictures that were made for looking at (red,
green and blue in a format of pictures, any JPEG): their brightness may have been changed when they were written.
`exposure_differs` names the experiments with another exposure than most; for positive nuclei it is not said, because every
experiment has its own limit. The order of the lines is n, `one_population`, bits, settings and pixel sizes, exported
pictures, exposure, days.

**Known limits.** Settings that no file records cannot be judged: groups with other settings are then compared like all others,
and only groups without a record beside groups that have one are named. Where the settings differ between units, the spread is that
of the units that hold both groups: a second cell line with units of its own does not add to it. Three differences of three
groups that rest on different units (A − B, B − C, A − C) need not add up; each states its own n.

**The threshold of a positive nucleus** can be set by the researcher, by the distribution of the images or by a control
without the primary antibody. Versions 2.x test a positive number or proportion only with the last one. Version 3.0.0 tests
all of them ([design](drafts/researcher-flow/plan.md) §4: one threshold for all groups of an experiment), and the legend and
Methods say how the threshold was set.

**The figure** is always the publication figure and is always drawn, at every width that is offered: a unit that lacks a group, a
group without any value and units that hold nothing in common keep their places. The names of the groups are broken over lines,
then written smaller (not below 5 pt), then slanted, then upright, and the names of the experiments beside the panel are broken;
the figure becomes as high as they need. No name is shortened. In a figure of a fixed width the brackets keep the P values, or
nothing where these do not fit, and the legend has the rest; it becomes wider than asked only for more groups than it has room
for (a plate of wells). More than 12 experiments or animals are joined by lines and not told apart by colours. More than three
differences are in the legend and the table, without brackets.
The value axis ends at the numbers around the values, and begins at 0 when an amount lies only a little below it (up to 2% of
the largest value): that is what a subtracted background leaves of nothing. The axis and the intervals of a share go from 0%
to 100%; where an interval reaches beyond, the legend says that it is drawn only so far, and the tables hold all of it.

**Why the spread is common to all groups.** With three experiments, a spread estimated for each pair alone finds few of the
differences that are there. `scripts/simulate_group_tests.py` (20,000 studies for each line; a difference is found when its
Holm-adjusted P value is below 0.05):

| Four groups, n = 3 | Finds a difference of 3 SD | Finds one that is not there | The same, one treated group spread 3 times as wide |
|---|---|---|---|
| Independent units, common spread (default) | 73% | 4.0% | 7.6% |
| Independent units, Welch t for each pair | 35% | 2.5% | 3.2% |
| Units hold all groups, blocks (default) | 66% | 3.8% | 6.8% |
| Units hold all groups, paired t for each pair | 21% | 4.7% | 4.6% |

The common spread has a price: when one group is spread much wider than the others, a difference that is not there is found
in 6 to 9 of 100 studies instead of 5. `separate-variance` avoids this.

### How brightness is decided 1.0.0 (2026-12-25)

`brightness/1.0.0` (`brightness.py`; [design](drafts/researcher-flow/plan.md) §4) decides for one colour, from the background
found in every compared image and from the settings that the files record, how the measured values become comparable. It
reads no pixel. The compared brightness of a region is `(measured − background) × factor`, for a sum over a region
`(sum − pixels × background) × factor`.

- **All images above their background, or none.** An image without a level of its own gets the middle one of the images of the
  same experiment that were taken with the same settings. When one is still missing, all values stay as recorded
  (`basis: "as_recorded"`), because a mixture would compare a corrected with an uncorrected image.
- **Exposure.** When the exposures of a camera differ, what lies above the background is multiplied by the usual exposure
  divided by that of the image. The usual one is that of most images. It is never done without a background, for exported
  pictures, or when an exposure is not known; then the exposure is a setting that differs. A file that lacks its exposure
  gets that of its experiment when all others there agree.
- **A scanning microscope has no exposure** (`scanned`). It writes the time of the whole image, and the light of a pixel does
  not grow with it. In Zenodo 7950222 (Nikon A1, ND2) the files of one experiment say 3 s for one group, whose colours were
  scanned one after the other, and 1 s for the others; the nuclear stain is equally bright in both (median 0.8 to 1.1
  thousand and 0.4 to 1.1 thousand above the background). Dividing would make a threefold difference that is not there.
- **Stacks.** With a background the brightness is the sum of the planes times their distance, so it does not depend on how
  finely the depth was cut; without one it is the mean of the planes. Stacks that show a depth differing by more than 25%, and
  a stack beside a single plane, count as taken in another way.
- **Settings that nothing makes up for** (gain, digital gain, binning, detector, light power, pinhole, objective, scanned or
  not, number format, exported or not; [what they are](#acquisition-records-100)) are listed (`settings_left`); `comparable`
  says that there are none. What a file does not record is not known to differ. What they mean for two groups is decided in
  [group comparison 3.0.0](#group-comparison-300-2026-12-25).

A background taken from the other images of the experiment was tried by leaving out each image in turn: nine of ten lie
within about 4% of the brightest nuclei of their own level in S-BIAD1013 (three colours), S-BIAD1493 and Zenodo 14228726. In
Zenodo 7950222, whose detector voltage and pinhole differ within the experiments, it is 19% for one colour.

### Positive nuclei 1.0.0 (2026-12-25)

`positive-nuclei/1.0.0` (`positive_nuclei.py`; [design](drafts/researcher-flow/plan.md) §4) finds the limit between negative
and positive nuclei from their brightness ([above](#how-brightness-is-decided-100-2026-12-25)), for
every experiment from all of its nuclei, those of all groups together. A nucleus is positive when it is brighter than the
limit; equality is negative. The gates of earlier versions keep their meaning.

**The scale** is `asinh(x / c)`, logarithmic above `c` and linear around zero, with `c` the absolute brightness of the darkest
hundredth of the nuclei, at least a hundredth of the distance from there to the brightest hundredth.

**Two populations.** The nuclei are smoothed on this scale with a normal curve of width `1.06 × 0.5 × n^(−1/5)`: nuclei of one
kind differ by about a half. Between two tops, the stretch is the part around the lowest point where the density stays below
the lowest value plus a tenth of the way up to the smaller of the highest tops on both sides. It divides the nuclei when

- its lowest density is at most half of that smaller top, and
- the smaller population is not the end of the larger one: with `s` the mean distance of the larger one's nuclei from its top
  towards the stretch (at least 1 when it lies above), `L` the length of the stretch and `m` nuclei in it, the binomial
  probability that at least `k` of `k + m` nuclei lie beyond it, each with the chance `exp(−L / s)`, is at most 1 in 10,000.

The limit is the middle of the widest such stretch. Fewer than 10 nuclei show no populations.

**One population.** In this order:

1. When other experiments divide, their limit (the median): as it is when a brightness means the same in all of them
   (`comparable`), else as far above the negative nuclei as there, in units of how far these reach.
2. When none divides but all nuclei together do, that limit; only if the median nucleus of every experiment lies on the same
   side of it, else the two populations are the days.
3. The upper end of the negative nuclei: with `t` the brightness at the top of the density (smoothed twice as wide), and the
   spread `1.4826 × median(t − x)` over the nuclei below it, on an asinh scale that turns at `t`, the end is 2.326 spreads
   above `t`; at most the brightest nucleus. If the bright side spread like the dark one, 99 in 100 would lie below. The
   nuclei above `t`, among which the positive ones are, play no part.

Where a brightness means the same in all experiments, a limit from the first or second case that lies below the third gives
way to it, unless the middle of the nuclei lies above that limit: then they are the positive ones. **A control without the first antibody** gives a least limit,
the upper end of its nuclei as in 3; nuclei that all lie above it are positive. **Animals that hold one group each** have one
limit from all nuclei together when a brightness means the same in all.

**One number for all** (`shift`) moves every limit to `zero + (limit − zero) × 2^shift`, where `zero` is the background, or
the darkest hundredth of the nuclei when there is none. The same number means the same whatever the staining or the exposure of
a day was, and every limit can be reached. The result holds the version, the shift, the limit before and after it with where it
is from, and for every experiment a histogram on one common axis; saved limits classify again without any calculation.

**How it was chosen.** On EdU, pRb and p21 of S-BIAD1013 (37 wells drawn at random, five plates, 22,851 nuclei) and c-Fos of
Zenodo 14228726 (three experiments, 3,942 nuclei). How populations are found was fixed before the other studies were opened and
kept afterwards; the shift, the conditions for a common limit and the bound at the brightest nucleus were changed after them,
none of them by trying values. Truth is what Claude, an AI and no expert, saw in 1,119 single nuclei without their value,
experiment or group; 120 of them (EdU, plate 849) had been drawn without an outline on the marker and were not used. Clear and
weak nuclei count as positive, unsure ones and debris are left out, and every nucleus counts for as many as it was drawn from.
Called wrongly:

| | This rule | Otsu | Otsu, logarithm | Two normal curves, logarithm | Triangle | Mode + 3 spreads |
|---|---|---|---|---|---|---|
| EdU, plate 863 | 4% | 20% | 4% | 4% | 4% | 16% |
| pRb, plates 849 and 863 | 8%, 8% | 18%, 15% | 8%, 8% | 12%, 11% | 8%, 7% | 5%, 11% |
| pRb, plate 368 (many weak nuclei) | 21% | 25% | 12% | 4% | 13% | 8% |
| c-Fos (one population with a tail) | 28% | 26% | 23% | no limit | 26% | 20% |
| *Studies opened afterwards:* EBOV NP, organoids (Zenodo 17586960) | 2% | 5% | 45% | 2% | 0% | 62% |
| γH2AX, 8 bits (Zenodo 7673199) | 0% | 27% | 4% | 3% | 18% | 0% |
| Pax6, nearly all positive (S-BIAD1493) | **92%** | 49% | 22% | 27% | 29% | 65% |

No rule is best everywhere. This one was chosen for what it does when the share of positive nuclei changes. Real negative and
positive nuclei put together to known shares, 3,000 at a time (part called positive):

| True share | 0% | 1% | 5% | 20% | 60% | 80% | 95% | 98% | 100% |
|---|---|---|---|---|---|---|---|---|---|
| EdU, this rule | 1.5 | 1.6 | 5.4 | 20.5 | 60.3 | 80.2 | 95.0 | 98.0 | **0.2** |
| pRb, this rule | 9.6 | 1.0 | 5.0 | 20.0 | 60.0 | 80.0 | 95.0 | 98.0 | **0.4** |
| pRb, Otsu | 25 | 0.9 | 4.5 | 18 | 54 | 68 | 53 | 48 | 44 |
| pRb, Otsu, logarithm | 47 | 39 | 5.1 | 20 | 60 | 80 | 95 | 69 | 66 |
| pRb, triangle | 35 | 1.0 | 5.0 | 20 | 60 | 80 | 81 | 8 | 9 |

Between 2% and 95% its limit moves by a factor of about two within the wide gap, that of Otsu into the positive nuclei. Where
there is one population the other rules call anything between 0% and 98% positive; this one 0 to 15%, and it says so. Of
2,600 random pieces of runs with one population, 15 to 1,000 nuclei large, two were divided. Of runs with two, it finds them
in 58% with 30 nuclei, 84% with 60, 95% with 100 and always with 300; where three runs of 30 do not divide one by one, all
their nuclei together do in most cases. 100,000 nuclei take 0.02 s.

**What it does not do.**

- **Nearly all nuclei positive in every experiment** (Pax6; 100% in the table): the only population is taken for the negative
  one and none is called positive. Nothing in the values tells the two apart, and the result says that the nuclei do not
  divide. A control or the shift sets it right.
- Weakly stained nuclei between two populations are mostly called negative (pRb, plate 368). Of a tail that overlaps the
  negative nuclei it takes the clear part: of the c-Fos nuclei that were seen as clearly positive two in three, none of those
  without a signal.
- Markers of the membrane or the cytoplasm are not told apart inside the nucleus. For E-cadherin (Zenodo 7950222, 26 images,
  other settings within two of its three experiments) no rule follows the counts of the authors (correlation −0.4 to 0).
- One common limit of animals leans on those with the most nuclei: 2,003 with all nuclei of Zenodo 17586960, 1,125 with 400
  of each.

`fixtures/public/positive-nuclei/nuclei.json` holds a random part of the values and all judged nuclei; `tests/test_positive_nuclei.py`
calculates the formulas again and keeps the successes and the failures. Dividing where few cells lie between two populations,
and a spread from one side of the mode, are what automatic gates of flow cytometry do
([OpenCyto](https://doi.org/10.1371/journal.pcbi.1003806), [flowDensity](https://doi.org/10.1093/bioinformatics/btu677)); a scale
that is linear around zero is theirs, too ([logicle](https://doi.org/10.1002/cyto.a.20258)). Markers such as Ki67 are graded
([Miller 2018](https://doi.org/10.1016/j.celrep.2018.06.110)): a limit is a decision, and the histogram shows it.

### Positive nuclei 1.1.0: one limit for images that were taken alike (2026-12-26)

`positive-nuclei/1.1.0` (`decide_positive_alike`) is the rule of 1.0.0 without any change, applied separately to each class of
images that were taken with the same settings. The classes (`brightness.taken_alike`) follow from the settings that
[brightness 1.0.0](#how-brightness-is-decided-100-2026-12-25) leaves uncorrected: an exposure that was divided by parts nothing, and an image
whose file does not record a setting goes to the largest class that it does not contradict. Within a class all experiments
are judged together, as in 1.0.0 where a brightness means the same in all of them; nothing is taken from one class to another.
Where all images were taken alike, the limits are those of 1.0.0. Saved figures keep 1.0.0. This version stands ready; no
comparison asks for it yet.

**Why.** In the E-cadherin study of Zenodo 7950222 the images of one staining were taken with six gains, four laser powers and four
pinholes. One limit for all of them fits none. Percent positive (CRISPR / DMD / healthy) in two of its three stainings, 60 images; the
third has not been looked at. The value is the mean over nucleus and ring:

| | first staining | second staining |
|---|---|---|
| Counted by the authors | 12.9 / 0.1 / 15.1 | 9.8 / 0.1 / 4.4 |
| 1.0.0, inside the nucleus | 2.2 / 0.4 / 1.2 | 17.6 / 3.9 / 1.6 |
| 1.1.0, inside the nucleus | 17.6 / 1.8 / 4.9 | 6.3 / 1.0 / 4.8 |
| **1.1.0, nucleus and ring** | 16.8 / 0.7 / 4.9 | 5.6 / 0.6 / 4.8 |

**What it does not do.**

- **Flat, dim cells are missed.** In this study the positive cells are flat, and their membrane lies 10 to 20 µm from the nucleus. The
  authors saw the pattern of the membranes; this rule sees how bright a cell is next to its nucleus. It finds the bright cells of a
  colony and misses the dim ones beside them. That DMD has almost none comes out; how many the others have does not (healthy, first
  staining: 5% instead of 15%), nor which of the two has more. Single images agree badly with the counts (correlation 0.27 and 0.79).
- **A group with settings of its own.** Where most nuclei of such a group are positive, they are taken for the negative ones and its
  share shrinks. A brightness of other settings says nothing here, so nothing can repair that. The comparison does not test groups
  that were taken differently in every experiment. It has to be given the classes: setting by setting two groups can look half
  alike and share no class. Where the groups were taken alike in only one of several experiments it still tests them.

### The place of a stain 1.0.0 (2026-12-26)

`stain-place/1.0.0` (`stain_place.py`) decides once for a stain, from the nuclei of all compared images together and never by
group, whether it is in the nucleus or in the cell around it.

1. The nuclei that have the stain: the brighter of inside and ring lies above the limit of
   [positive nuclei](#positive-nuclei-100-2026-12-25), and at least the brightest tenth, no fewer than 10.
2. The ratio: the median of their insides over the median of their rings, above the background. 1.8 or more: in the nucleus.
3. Between 1 and 2 the name of the stain goes before the pixels, where its place is known (E-cadherin, cPARP). Without a background or a ring
   the name decides, and else the nucleus. One press of the researcher goes before everything.

**Values.** A stain of the cell is measured as the mean over the nucleus and its ring together (`cell_mean`); without a ring, over
the nucleus. For stains that move between the two (p65, YAP, FOXO), the ratio of a nucleus is `log2((inside − background) / (ring − background))`,
and the value of an experiment the mean over its nuclei; a nucleus or ring that is not above the background has none.

**On what it was tried.** The rule and its numbers were chosen on these images, so they do not prove it. The images kept back
(`fixtures/public/stain-place/images.json`, part `last`) have not been measured yet.

| | Ratio | Place |
|---|---|---|
| Human Protein Atlas: 10 nuclear proteins, one image each | 1.91 to 20.7 | nucleus, 10 of 10 |
| 20 proteins of membrane, cytoplasm and organelles; microtubules in the same 30 images | 0.25 to 1.68; 0.14 to 1.21 | cell, 50 of 50 |
| Zenodo 6643470, three nuclear stains; c-Fos (Zenodo 14228726) | 2.18, 2.63, 6.52; 2.75 | nucleus |
| E-cadherin, vimentin (Zenodo 7950222) | 1.13, 0.85 | cell |
| GLUT1, CD8 in tumours; Ebola virus and epithelial marker in organoids (Zenodo 17586960) | 1.07, 1.03; 0.97, 0.90 | cell |
| cPARP (Zenodo 11237850): dead round cells are bright all over | 1.13 | cell by the pixels, nucleus by its name |

The nuclear proteins of the atlas end at 1.91 and the others at 1.68: the gap is narrow, and an image with few cells can fall on the wrong
side. The ratio of log2 follows the treatment: NF-κB −0.27 without TNF and 1.55 after 30 minutes; FKHR-EGFP −0.50, 0.41 and 2.02 in three
wells of BBBC013; a kinase reporter (S-BIAD478) 0.37 and 0.53 after 40 minutes at the two doses and −0.08 without.

**Why not the ring alone.** It holds few pixels, and the noise of a dark place makes positive cells. In organoids where about 560 specks
had been outlined as nuclei, the ring alone called 27% of the cells without virus positive on the first day (nucleus and ring 6%; with virus 23%). The mean brightness of
whole images gave the wrong order in the E-cadherin study, and the stained area in the organoids; neither is offered in its place.
Of CD8 in tumours more cells are called positive (up to 8%) than one sees in the picture (about 1% in the part looked at).

### Unresolved-nucleoli policy 1.0.0 (2026-10-26)

Requirements Q-05; design and options in
[genellect/cytellect#109](https://github.com/genellect/cytellect/pull/109).
Without the policy, statistics on a nucleolar or nucleoplasm revision still require
every parent nucleus to be a `candidate` (and, for nucleoplasm, a non-empty
nucleoplasm). With it, a nucleus whose nucleolus was not established stays in the
ledger as missing instead of being removed (`compartment_review.py`).

- Kept as missing: parents recorded as `no_candidate` or `indeterminate`, and
  candidate parents whose nucleoplasm is empty after subtraction
  (`empty_after_subtraction`, nucleoplasm revisions only). Their nuclear masks,
  measurements and IDs are unchanged.
- Still stopped: `processing_failed`, `unclassified`, `review_required` (saved
  candidates of a truncated parent await the researcher's review; whether to count
  them individually needs its own rule), `not_measured_recipe`, `legacy_candidate`,
  `none_after_edit` (`compartment_state_not_missing`), and a state table that does not
  list every missing parent (`compartment_ledger_invalid`). An unexcluded
  experimental unit without any value still stops the comparison
  ([region comparisons](region-comparisons.md#input-ledger-and-missingness)).
- Ledger per field: all parent nuclei; resolved (with an established compartment);
  missing by reason; explicitly excluded (nucleoplasm region exclusions, which are
  parent nuclei; part of resolved). nuclei = resolved + missing.
- Confirmation: a cohort request names the policy (`compartment_missing`) and the
  review sends, per field, the missing count by reason. The API rebuilds the ledger
  from the revision's provenance and accepts the review only when the confirmation
  equals it exactly (`compartment_missing_confirmation_mismatch`); the review record
  keeps the policy and the ledger. `GET /v1/revisions/{rid}/compartment-ledger`
  returns the ledger before the review. Statistics stop when the ledger no longer
  equals the reviewed one (`compartment_missing_ledger_changed`). Since owner decision 11
  (2026-11-21, genellect/cytellect#257) the workspace sends the ledger it read as the
  confirmation without asking the researcher to tick it first; the result's n breakdown and
  the line beside its sentence show the missing nuclei. The API checks are unchanged.
- Results (common-statistics 2.0.0 comparisons and descriptive results) carry
  `compartment_missing`: per condition and experimental unit, fields, nuclei,
  resolved, missing (with reasons) and excluded. The missing fraction is
  missing / all nuclei; exclusions never shrink the denominator.
- Warning (`compartment_missing_rate_differs`): within one run (the field's `pair`;
  fields without a run form one run), the groups' missing fractions (missing / all
  nuclei, summed over the run's units of each group) differ by at least 10
  percentage points, decided with exact fractions. Groups without nuclei have no
  fraction. Runs whose differences cancel out are each warned. The threshold was
  fixed before it was applied to any data; no warning is not evidence that no
  selection related to the treatment remains.
- Values describe the nuclei whose nucleolus was established, not all nuclei, and
  are not a bias-corrected estimate of the treatment effect.
- Associations refuse a revision reviewed under the policy
  (`compartment_missing_association_unsupported`): their result has no place for the
  ledger.
- The comparison figure exports `compartment-missing.csv`; comparison and
  descriptive Methods state the policy, every group and unit's missing / all nuclei
  and the warning. Descriptive exports keep the ledger in `figure-data.json`.
  Export replay and the in-browser runtime recompute the same ledger from the saved
  review record.


### Selecting a fine-tuned nucleolar checkpoint

Parent-conditioned protocol 4.3.0 accepts `cpsam_v2`, `ncl-r1-step0375` and
`ncl-r1-step0750` with the exact model/SHA pairs in the runtime manifests.
Model selection changes the weights; it does not change input pixels, parent
nuclei, preprocessing, nuclear-scale rejection, signal-support refinement or
measurement arithmetic. The selected ID, SHA-256, model metadata and actual
runner hash accompany the result. Saved recipes retain their selection and
the standard model remains the default. AI proposals preserve manual selection.

Local CPU execution verifies the selected file before loading. The GPU image
contains all checkpoints; the server verifies them before accepting requests.
For the standard model, the server retains the exact previously deployed runner
to serve installed clients. New clients accept that pinned runner only for
`cpsam_v2`; fine-tuned models require the current runner identity. See the
[adapter record](../engines/cellpose/README.md#cytellect-nucleolar-checkpoints).

## Channel-neutral nuclear gate 1.0.0

`channel-gate/1.0.0` classifies the saved arithmetic mean of one explicitly
identified channel inside each exact parent nucleus. It does not infer a stain
from its channel number or rename a stain as GFP. Raw and corrected means are
separate choices; an absent corrected value is unclassified, never replaced by
its raw value. The legacy GFP contracts and saved recipes keep their meaning.

The new filter supports a manual threshold, a negative-control percentile per
acquisition date, and exploratory Otsu per acquisition date. Percentile and Otsu
arithmetic are shared with the existing gate. Negative controls require at least
20 evaluable control nuclei per date; a missing date or insufficient control
population leaves the corresponding classifications missing. A mean strictly
greater than the threshold is positive; equality is negative. Control, excluded,
failed and unclassified observations retain their separate statuses and reasons.
Manual and Otsu thresholds are exploratory and do not establish biological
positivity without a suitable experimental control.

Classification returns a digest of the channel meaning, saved nuclear means,
canonical mask identities, metadata, exclusions, thresholds and full per-nucleus
decisions. Formal descriptions and comparisons require the digest and recompute
it against their frozen cohort. A changed source or experiment record requires
explicit reclassification; the browser never silently substitutes a new gate.
Preview classification does not review or adopt the source. The existing review
and experimental-unit requirements still apply to formal statistics.

For field positive count and positive fraction, the same decision record supplies
the numerator and denominator. Positive fraction is positive / (positive +
negative), before the requested positive/negative subset is selected. Missing,
control and excluded nuclei are reported separately. A zero denominator is
missing, not zero. Choosing the negative subset cannot turn its positive fraction
into zero. These are nuclear positivity summaries, not a cell-count or DNA-ploidy
assay.

When a positive or negative subset is selected by a channel and the intensity of
that same channel is then described or compared, the selected values are bounded
by the threshold by construction. The result carries
`channel_gate_selection_and_outcome_share_channel`, the gate record states it and
Methods say that a difference in that channel between the subsets is not an
independent finding. Other channels and area metrics are not marked.

## Explicit region partition table 1.0.0

`region-partition/1.0.0` measures two explicitly selected memberships in one
native measurement channel inside each exact parent nucleus.
`region-partition-table/1.0.0` binds this calculation to owned, succeeded, frozen
source revisions, original pixel/file hashes, canonical label hashes, confirmed
calibration and saved exclusions. A target or reference can be a saved manual or
imported membership or an exactly bound nuclear compartment. Nonzero membership
labels need not be parent IDs. Both memberships must lie inside the selected
nuclei and be disjoint; they need not cover the whole nucleus. The reference is
never inferred from the remaining pixels.

For each membership, area is its pixel count, mean is the arithmetic mean of its
original pixels and integrated intensity is their sum. Confirmed XY calibration
also gives area in µm². With background median `b` from that nuclear revision's
saved, confirmed measurement-channel ROI, corrected mean is `mean - b` and
corrected integrated intensity is `sum - area * b`. Automatic background
candidates do not establish this ROI. Without it, corrected values are missing.

`K = target mean / reference mean` and `log2K = log2(K)` are computed separately
for raw and corrected values, only when both means are positive and the result
is finite and representable. There is no epsilon, clipping or raw fallback.
An empty region, unresolved compartment, exclusion, nonpositive mean or
out-of-range ratio retains its reason; an unresolved structure never becomes a
zero-valued measurement. Excluded parent IDs and reasons remain in the table.
The historical `log2_nucleoplasm_over_nucleolus` metric is unchanged: selecting
nucleoli as target and nucleoplasm as reference in the new table uses the
opposite ratio direction.

The JSON and CSV use the same server builder. Actual `reviewed` and current
`adopted` flags accompany all three sources; the server resolves adoption from
the saved field selection. The read-only table is a `preview` until every source
is reviewed. Viewing or exporting it never changes review/adoption decisions.
The CSV includes raw/corrected values, missing/exclusion reasons, units, source
provenance and Methods. This table is not yet a common-statistics, figure or replay
source. It reports an apparent intensity partition ratio: linearity, bleaching,
compartment-level saturation and concentration interpretation need experimental
validation before a physical partition coefficient can be claimed. Saturation within the
target and reference regions is not evaluated by this table (its screen, CSV Methods
and this section say so); saturated pixels can bias K.

The registered public DS6a consistency check is reproducible with
`python scripts/verify_research_measurements.py --out <new-directory-outside-checkout>`.
It verifies the seed hash, byte-exact restoration, per-field adopted sources,
native pixel arithmetic and JSON/CSV agreement without running a model or
changing scientific review decisions. It is not an independent detector benchmark
or evidence of biological validity, experimental independence or researcher task
completion time.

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
is negative, to the largest one, in 65,535 steps. A few stray values, as after a division by almost nothing, must not press
everything else into a few steps: the line goes at most 100 times the range from the 0.01st to the 99.99th percentile beyond
that range, so that a small object 100 times brighter than all the rest keeps its brightness. At the dark end it then begins at
0 again, or at the percentile where that is below 0 or more than 100 times the range above it, as in an image on a large
constant. Values beyond the line are cut to its ends. A pixel without a number is 0. The line, and how many pixels were
cut or had no number, are in the provenance of the detection (`copies_seen_by_the_detector`) and in the exported Methods. The
hash that binds saved outlines to their image is that of the plane itself. The measurement never uses the copy.

**Brightnesses in the settings and records of a detector** are values of the image, always (`detector_units.py`): a threshold or
a difference that a person enters, and the thresholds that a detector records. In the type of a setting stands whether it is a
brightness (moved and scaled with the line) or a difference between two (scaled only); a test fails for a setting that does not
say what it is. A threshold lies on the line with room above it, wherever the line would have ended. What lies above it, the image
decides and not the rounding to steps: a pixel that equals the threshold is not above it in the copy either, as an empty margin of
zeros at the threshold 0 (`levels` in the record of the copy). The detector of NCL objects
(3.0.0) reads the values themselves and needs no copy. Its usual settings are counts of a camera: in an image of fractions
whose whole range is smaller than the difference they ask for, a nucleus is `indeterminate`, not without nucleoli. The marker
detectors 2.x take off a background with a ball that is as high as its radius, in steps of the copy as in counts of a 16-bit
image: the same image in other units can give somewhat other outlines (in one of four colours of a public image 19 % more
area). Of a stack along Z an import measures the sum of the planes, and the detectors see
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
(`acquisition_value_types_differ`), as for different exposures; a description of such images says the same. So it is when one
threshold decided in images of different types which nuclei are positive, as when the control fields hold 16 bits and the others
fractions (`gfp_gate_value_types_differ`, `channel_gate_value_types_differ`); where no nucleus is left for that, this is the reason.

**One colour of many images** (`one_colour.py`). Images of several days name and number their colours differently. Whether two colours are
the same is decided in one place, for the results, the sets of results, the gates, the names in figures and the list of stains on the screen. Every
colour of every image belongs to exactly one class, so the answer does not depend on the order of the images or on their IDs:

| A colour of an image | Its class |
|---|---|
| shows the nuclei in this image (by its recorded role, whatever its ID or name) | the nuclei. No other colour is ever one with it, also not under the same ID |
| has a name: what was stained, with which dye ("NPM1-488") | all colours of that name, in any way to write it (EdU, edu; NCL, nucleolin). NPM1-488 and NPM1-568 are two |
| has a part of a name: a dye, a line or a shade alone ("488", "Green"), or a target without its dye ("NPM1") | the one name of the analysis that it can be a part of, where there is exactly one, and none of the images holds both; else a class of its own |
| has no name ("CH2", "c1") | that of the same place (its ID) in the images that were taken alike: as many colours, the nuclei under the same ID. If exactly one name is recorded for that place, it is that name |
| has the name of another colour of its image | its place decides, as without a name |

- A request names a channel ID. It stands for the nuclei where it shows them in most images, else for the class that most images have under that ID;
  of equal numbers the first in the order of the images on the screen (`image_order`). Images that were left out decide nothing.
  Where one ID holds several stains, each rarer one with a name is asked for by the ID and a mark of its name (`ch2--` and ten signs), so the
  list on the screen offers all of them; rows and exports keep the plain ID.
- `GFP` alone beside `GFP-NPM1` is one colour by this rule: an empty-vector control is compared with the fusion in one channel, which is what
  it is made for.
- Images that do not have the class are left out of that result alone, and the result names them (`other_stains`). Where values are compared within
  experiments (2.x), an experiment that loses a group by this is left out as well, and said (`unpaired`).
- The nuclei can have another ID in some images. They are compared by their role and by the way they were detected (the recipe without that ID). A
  joined revision names one ID in its recipe and the others by field in `nuclear_channels`; every table, saved row and exported file keeps the ID of
  its own image, and a result says which it read (`measured_channel_id`).
- Different nuclear stains (DAPI beside Hoechst) show the same nuclei: area, count, shape and the other stains are compared as
  ever. The mean and integrated brightness of the nuclear stain itself is described, but not tested, because the dyes do not
  shine alike (`acquisition_nuclear_stains_differ`). Comparison 3.0.0 compares it by the ratios within the runs where every run
  has one dye throughout.
- Results that were saved before 2026-12-27 are calculated again without these rules: their images all had the same names.

### Saturated pixels (saturation/1.0.0)

A pixel is saturated when it holds the largest value that the image can hold: the detector or the file could not go higher, and its
true brightness is unknown. Which value that is, is decided once for every image and colour (`saturation.py`), in this order:

1. The end of the detector's numbers where the file records how many bits it has (12 bits: 4,095; `recorded_bits`), else the end
   of a type of 8 or 16 bits, 255 or 65,535. A record that a value goes beyond is not used: the values were changed after the image
   was taken.
2. A limit that shows in the values. At least 10 pixels hold the largest one, and at least three times as many as the median of the
   eight values below it. At exactly the end of 10 to 16 bits (1,023, 2,047, 4,095, …) two pixels are enough. An image with fewer
   than nine different values has none.
3. In an image of 8 or 16 bits without such a limit no pixel is saturated. No detector gives fractions or numbers of 32 bits: they
   were calculated from what it gave (scaled, averaged, deconvolved, added as by "Sum Slices" of ImageJ), which can hide its limit,
   also where they are whole numbers. There it is **unknown**, never 0 %. Where a limit shows in such values, it is where all that
   went into a pixel was cut off: the share of the regions with such pixels is given, and of the others it is unknown
   (`elsewhere_unknown`), unless the values are still those of a detector: whole, and ending at 255, 1,023, 2,047 … 65,535.

Of a sum along Z that Cytellect makes the added planes decide, not the sum: a pixel is saturated where it is in any of them, which
their largest values show.

`storage_limit_fraction` is the part of a region's pixels that are saturated in this sense; where that is unknown it is null, with
`storage_limit_missing_reason: storage_limit_unknown`. `acquisition_saturation_fraction` stays for a limit that a person enters, and
then no other is looked for. The channel's provenance says how the limit was found (`saturation`: `limit`; `found_by` =
`type`, `recorded_bits` or `values`; `of_added_planes`), except where it is simply the end of 8 or 16 bits, as in every result
before 2026-12-25: these keep their bytes and are calculated again as they were.

No comparison is refused because of saturated pixels. The result counts the regions that have some, and those of which nobody can know,
for each condition (`selection.saturation`), warns of both separately (`selected_regions_have_saturated_pixels`,
`saturation_of_selected_regions_unknown`), and the Methods and the legend of the figure say it with numbers and shares.

The rule was chosen on 157 planes of [the varied public images](varied-images.md) (IDs A, B, C, E, G) and not changed
afterwards. To test the second step, the known end of an image was hidden by saving it as fractions:

| Images | Hidden ends found (10 pixels or more) | Found at no known end |
|---|---|---|
| Chosen on: 157 planes | 67 of 75 | 3, one grey picture saved in three colours, all at 254 |
| The other varied images and files of all makers: 658 planes | 154 of 168 | 5: three colours of one exported picture, one image of fractions (2,047 pixels) and one of 8 bits (13 pixels at 254) |
| Images not looked at before: 382 planes of 122 public files | 54 of 56 | 18 planes at 4,095 or 1,023 in 16-bit files that record no bits |

The ends that it misses are those of coloured pictures of 8 bits, where 255 is the known end. On the images of the last row, none of
the 287 planes without a limit was given one, also not when they were made so dark that about 4, 12 or 40 different values were left;
cut at their own 99.9th percentile, 262 of 285 were found. The other 23 are dark (they were cut at 4 to 61 counts): the values just
below the cut hold more than a third as many pixels themselves, so that it does not stand out. None of 11 planes with the numbers of
regions was taken for one.

**Limit.** An image that was calculated and saved again in 8 or 16 bits (deconvolved, divided by a flat field, stitched with
blending, a sum that stays below 65,536) shows no limit any more, and says 0 %. A maximum filter does the opposite: it repeats the
brightest pixel in those around it, which looks like a limit. With a radius of 2 pixels this was so in 58 of 93 public planes that
have none; in most of them 21 pixels were taken for saturated ones.

### Limits that stay, and what happens at them

| Limit | Value | Reason | What happens |
|---|---|---|---|
| Pixels of the copy in which nuclei are detected | 4 × 10⁸ | The work grows with it: 5 to 10 processor seconds per 10⁶ pixels | A larger copy is made this large; the record holds both sizes |
| Enlargement for small nuclei | 3 times | Nine times the work; four times found hardly more | Smaller nuclei are looked at in the copy enlarged three times |
| Time without progress | 1 hour in which no step of a job is finished: a run of a model, a band of rows, the values of a region | Ends a job that hangs. How long a job takes in all is not limited: it follows the fields, their pixels, nuclei and colours | `job_time_limit`. One run of a model may take 30 minutes; a run that hangs costs only its field |
| Memory of a job | 4 GB for the worker and its engine (`CYTELLECT_WORKER_MEMORY_MB`) | A computer that runs out of memory loses more than one job | A field with more than about 1.7 million rows (regions × colours, at 2.2 kB for each) is not measured: `region_rows_exceed_memory`, its outlines stay, and the other fields are measured. What was measured can be edited and exported: an edit measures its field again and needs no more, and the other steps read the rows one after the other from the file. Statistics hold their values of all fields together, about 8 kB for each region, which leaves room for about half a million regions. All else ends the job (`job_memory_limit`), as one region of more than about 3.5 × 10⁸ pixels of 16 bits (10 bytes for each) or 1.9 × 10⁸ of 32 bits (19 bytes). Calculated from runs with 655,360 rows and with a region of 7.9 × 10⁷ pixels |
| Positive regions of a large field, when touching ones are separated | 3,072 px | Wider than a tile: no tile sees such a region whole | A wider one stays cut along the borders of the tiles |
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
[the ring around it](#the-ring-around-a-nucleus-100-2026-12-26), `ring_mean` and `ring_px`, and changes nothing else. After the correction of an outline the rings of all nuclei are measured again, also where the other values are taken
from the saved table: the ring of a nucleus ends at the next one. New analyses that the server
plans use 1.4.0; the screens of the PC name 1.3.0. An
analysis that holds raw values keeps their version for the images that are added to it (`region_enqueue.raw_version_of`), so
that one figure never mixes them. Tables of 1.1.0 and 1.3.0 stay as they are and replay to the same bytes.

For each original-coordinate label and channel, mean and median use all original
pixels that hold a number; integrated intensity is their sum. The fraction of
[saturated pixels](#saturated-pixels-saturation100) and that at a limit which a person entered
remain distinct. Calibration is never inferred.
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

Without a block there is no level but a reason (`background_level_no_free_block`), and never a background of zero. A level at
the largest value that the image can hold is none, either (`background_level_saturated`): 255 or 65,535 by the type, or
the largest value of the image where a camera of 10 to 16 bits ends (1,023, 2,047, 4,095, …).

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
the tissue, and the level says nothing about it; the comparison [makes up for it or says so](#how-brightness-is-decided-100-2026-12-25). Pixels are not corrected for uneven illumination.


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

**Red, green and blue.** A picture in these three is one colour only when the three say the same at every pixel. Every pixel is
looked at, the dark ones too. Lead is the plane with the largest sum, and s the share of it that another plane has over all
pixels, Σ lead·plane / Σ lead².

- *Equal*: the three hold the same values. One of them is measured.
- *One hue*: every value of each other plane is s times that of the lead, but for the rounding: at most 1.5, for each plane of a
  sum. The lead is measured. So a second stain counts from a difference of 2 of 255 on, also in a single pixel, and a dark
  picture is measured where its light is.
- In a JPEG or WebP single pixels go astray, and packing them has mixed the three. There the mean difference over 7 × 7 pixels
  has to stay within 3 + 0.025 × the largest value of the lead. Tried on seven real exports of one stain (LAS X), with a piece
  of a real nucleus of 14 × 14 pixels, dimmed, in an empty plane: as saved it is seen from 2 of 255 on, in a JPEG of quality 90
  from 6 to 12 of 255 on, the later the brighter the first stain is. A picture of one stain with a scale bar or a text in
  another colour becomes three colours, and so may one that was packed more tightly (1 of the 7 at quality 75): nothing is
  lost, and one click makes it one.
- Everything else is three colours. Where the median of the smallest of the three is above 0.2 of the range, as with DAB, H&E
  or a photograph, the field is marked: there a larger value means less stain, and only number and area mean something.

Values of a TIFF, PNG or JPEG of this kind are those after the picture was adjusted for the eye. The axis of a figure, the
Methods and the table of an export (`intensity_source=display_code_rgb`; `sum_of_z_planes` for a sum) say so.

**Numbers of regions.** A picture of whole numbers is set aside as a drawing of outlines when at least 90 % of horizontal
neighbours are equal, it holds two numbers or more besides 0 and fewer than one for 16 pixels, and each number is one piece
(at most 5 % more pieces than numbers).

**Files whose names can be read in two ways (same-place/1.0.0).** `WT_c1` and `WT_c2` are two stains of one place, or two places.
For each colour one plane is compared, of a stack the one in the middle:

1. It is reduced by the mean of blocks to at most 320 px a side. Its values are replaced by their ranks, and the difference of
   two Gaussians (sigma 1 and 8 px) leaves the pattern without noise and without slow changes of the light. The border is
   faded out.
2. The patterns of two colours are correlated at all shifts. Their agreement is the largest absolute difference between the
   correlation within 2 px of no shift and its mean beyond 16 px, in standard deviations of the latter. More than 12 counts as
   12; pictures of two sizes agree by 0.
3. The files are one place when the mean agreement over all pairs of colours, of up to 12 fields whose names differ by the same
   words, is at least 5. [How often that is right](validation.md#one-place-or-several).

Only which files are one field depends on it, and no value. The reading of the field and, for one place, the Methods say so.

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

**Two estimates.** The first is that of 1.1.0, the size of the connected foreground. It is right where nuclei lie apart,
and that of the clump where they touch. The second cuts the clumps: on a grid of at most 1,024 px (means of whole blocks,
Gaussian sigma 1 grid px) the foreground is what lies above the Otsu threshold after the background subtraction of 1.1.0
and is brighter than the mean of its surroundings (a window of a tenth of the long side); holes are filled, and a watershed
on the smoothed distance map cuts it at its necks. The typical diameter is that of the part size that covers half of the
foreground (parts of 9 grid px or more). It is right where nuclei touch, and that of the texture in a nucleus that fills
much of the field. When the two lie within a factor of 1.6 of each other, that of 1.1.0 is used, so that a field that 1.1.0
sized well gets the same detection copy, and the same nuclei, as before. Otherwise nothing that is known before a detection
tells which one is right, and the detector looks at both sizes, however far apart they are. The copy is sized as in 1.0.0:
40 px per nucleus, never enlarged, and with at least 16 px on its short side.

**Explained share.** It says how much of the image's structure the nuclei found account for. The model of the image gives
every nucleus its own mean and the rest the mean of its surroundings (Gaussian, sigma twice the typical diameter found);
the share is 1 − (squared differences from the model) ÷ (squared differences from the same background without nuclei), on
the grid of the second estimate. 1 is everything, 0 no more than an empty field, and it is below 0 where nuclei stand in
the wrong places. The background is smoother than the nuclei are wide however wide they are, so a nucleus that fills half
of the field is measured like a small one. Brightness beyond 1.5 times that of the usual nucleus (above the background)
does not count, because the few bright chromocentres of mouse nuclei, or the condensed bodies of dying cells, otherwise
hold more of the differences than all nuclei together, and a detection of nothing but those spots would win. The usual
nucleus is the median of what lies above the Otsu threshold of the square root after the background subtraction, and three
standard deviations above the noise.

**Looking again.** One detection is enough when its nuclei explain at least 0.65, are not typically wider than a quarter
of the long side, and are not narrower than 0.6 of the diameter that was looked for. Otherwise the detector runs again in
the same engine, never more than three times in all:

- too little is explained, or a typical nucleus spans a quarter of the field and could be a clump: on the finest copy and,
  when the best result still explains less than 0.65, on a copy with a third of the smallest side so far;
- smaller nuclei than expected: on a copy with a third of the side, where the texture of a nucleus disappears.

Copies within a factor of 1.35 of each other count as the same size.

**Which one is kept.** The detection that explains the image best, whatever its nuclei measure. How smooth the background
of an image is, is not known: pieces of a nucleus explain its texture as long as the background may follow the nucleus
around them, and a clump explains the image as long as the background may not follow a glow. So every detection is judged
against the backgrounds that go with the nuclei of all of them, and has to hold against each: the root mean square of what
is left open counts, in which one good value does not hide a bad one (an embryo taken for one nucleus explains the image
against a stiff background, and nothing against the background of its nuclei). A background that is smoother than half the
field hardly shows itself in it and counts in proportion. Of the detections that
explain at least 0.9 as much as the best one, those with at most 1.5 times the fewest nuclei remain (whole nuclei, not
their pieces), and of these the one whose nuclei are nearest to 40 px on its copy.

**No nuclei** is a result like any other. Objects that explain less than 0.02, on their own terms or against a background
that varies over an eighth of the field, are what a copy shows of an uneven background, and are discarded. A nucleus nearly
as wide as the field is hard to tell from such a background, so objects that explain more than they leave open (0.5) on
their own terms are kept, unless the finest copy shows none at all. In a noisy field a coarser copy, which averages the
noise, can show nuclei that the finest one does not; in an empty field it shows one object about as large as the field.

**Given diameter.** `nucleus_diameter_px` in the recipe (original pixels, 2–4,096) takes the place of the estimates: the
copy follows it, a detection with nuclei smaller than 0.6 of it is followed by one on the coarser copy, and the detection
nearest to the given diameter is kept, or none, as above. The API accepts it for a run; the screen does not offer it. Since
1.3.0 there is no upper limit to it.

**Record.** `detection_scale` in the provenance of a field holds both estimates (or that the diameter was given), the
diameter used, and for every detection why its size was looked at, its copy, the number of nuclei, their typical diameter
and the explained share, and which one was kept and why. The exported Methods text says the same for each field. The share
is not shown on the screen and asks nothing of the researcher.

**One analysis, one way.** The images that a figure compares are detected in one way. An analysis (workspace) that holds
nuclei of 1.0.0 or 1.1.0 keeps that way for the images added to it, for every run, repeat and new detection; a new analysis
uses the newest (1.3.0). Saved values never change. If several ways were used in one analysis all the same (a request to the API that
names one), images follow the way that most of its fields have. Fields of several ways, or with a given diameter, can still
be compared when the detector's settings agree: the set then has the recipe of the way that most of its fields have,
`nuclear_scales` in its settings and provenance names the way of every field, and the Methods text does so too. Masks are
reused only under the way they were made with. `CYTELLECT_NUCLEAR_SCALE=nuclear-size/1.1.0` in the environment of the server
(API and worker) takes the earlier way back into use for new analyses.

Limits: where nuclei less than about 8 px wide lie close together, more than half of them can be missed (the copy is never
enlarged; [1.3.0](#small-nuclei-and-large-fields-recipe-190-nuclear-size130-2026-12-25) enlarges it); StarDist normalizes a whole field at once and misses dim nuclei beside bright ones at every size; small bright
fragments of dying cells are counted as nuclei; a bright band of tissue in the field can be taken for a few wide nuclei and the
small ones beside it be missed ([1.3.0](#small-nuclei-and-large-fields-recipe-190-nuclear-size130-2026-12-25) does not); where few nuclei lie in a field, two results can explain it equally well
although one has a nucleus more; in super-resolution images of a single nucleus it finds only parts at every size; and
images that are not a nuclear stain (a colour merge, H&E) give no meaningful nuclei. The methods that were compared, the
images and the results by kind: [validation](public-nuclear-size-validation.md).

## Small nuclei and large fields (recipe 1.9.0, nuclear-size/1.3.0, 2026-12-25)

1.3.0 is the default of the API and of the runs that the server plans; a run that the screen builds itself names 1.2.0 until
the screens for [any image](drafts/open-any-image/plan.md) come. It is 1.2.0 without the bounds that one run of the detector
had set: the copy was never larger than the image, nor than 2,048 px a side and 2.7 million pixels. Saved 1.2.0 records
replay as described above.

**Small nuclei.** After the detections that the estimate asks for, 1.3.0 looks at one enlarged copy when the nuclei found are
narrower than 15 px in the finest copy of one run, or when that detection explains less than 0.65 of the image and an
estimate says that the nuclei are that small. In the enlarged copy they are 20 px wide, the least at which StarDist finds
nuclei well; it is enlarged three times at most. When the nuclei found are small only because larger ones lie in pieces
(smaller than 0.6 of the estimate), the coarser copy of 1.2.0 comes first. The detections are then compared by the rules of
1.2.0, and the enlarged one is kept only if it explains the image better, or as well with nuclei nearer to 40 px. A given
diameter leads to the enlarged copy directly. For an image whose nuclei are 15 px wide or more in that finest copy, 1.3.0 mostly makes
the detections of 1.2.0 and gives its result. It can differ by each of the three rules below: where something much wider lies beside
the nuclei, and, by the second rule, also where there is no such thing.

**Small nuclei beside something wide** (2026-12-27). In 1.2.0 the typical size of a detection is the one that covers half of the
area found, and a detection is judged by the brightness it accounts for. Two objects made of a bright band of tissue outweigh
hundreds of nuclei in both, and the coarse copy that shows the band as two nuclei won over the one that shows the nuclei. So in 1.3.0

- objects more than 8 times wider than the median object of their detection count neither in the typical size, which is then that
  median, nor in the explained share. The copy on which nuclei are about 40 px wide, where StarDist finds them best, holds
  nothing 8 times smaller: the smallest objects found on a copy are 5 px wide (4 to 6 px in most of 330 detections of 165
  images). So either the wide objects are not nuclei, or the copy is too fine for them, and a coarser one shows them alone;
- a detection with fewer nuclei is preferred to one that explains as much only if its nuclei cover at least half of the
  others: whole nuclei cover their pieces, and a band does not cover the nuclei beside it. This rule acts by itself, too: where two
  detections explain an image equally well and find different things, the one that explains more is kept, not the one with fewer
  objects (in a window of an electron micrograph, which holds no nuclei to find, 320 objects instead of 110);
- nuclei that lie on their copy less than 15 px wide, because it was made for something wider, are looked at on the finest copy,
  too (a fourth detection at most), and on an enlarged one when the finest shows them that small and less than 0.65 is explained.

The outlines of the detection that is kept are not changed: if wide objects are among them, they stay, and the record of the
detection (`outsized`) and the Methods text say how many.

Where the tissue lies beside a background with a texture of its own, more of that texture can be taken for nuclei than before
([validation](public-nuclear-size-validation.md#明るい帯のとなりの小さな核)).

**A field without nuclei** (2026-12-28, `nuclear_noise.py`). The detector stretches every image to its own darkest and brightest pixels, so
it outlines the noise of an empty field. To lose nuclei that can be seen is worse than to count some noise, so objects are taken away in one
case only: on an enlarged copy, in which one pixel is as wide as a nucleus. Its nuclei count only when the usual one (the median) stands out
from the noise of the image: its contrast `c` against its surroundings and its area `A` in pixels give `c × √A` of at least 10 times the
noise of a pixel, which is the root of the squares of the noise (Immerkaer 1996, times √(π/2)) and of one step of the numbers; where
neighbours differ more than 1.5 times as much across lines 8 px apart as elsewhere (a JPEG), in both directions, also of at least 3 × 8
times the usual difference across these lines. Otherwise the result is that of 1.2.0.

A size that the researcher gave is not put in doubt. The record names the objects that do not count (`noise`), Methods say why, and the field
has 0 nuclei: it stays an image of its experiment. In every other empty field noise can be counted, as under 1.2.0:
[validation](public-nuclear-size-validation.md#核のない視野の雑音).

**Fields beyond 4,096 px.** The size is looked for once and used for the whole field. Up to three windows of 2,048 px are
taken where neighbouring pixels differ most (mean standard deviation of blocks of 64 px, cut at its 99th percentile; a window
with less than half of the first one's contrast is left out). Each is searched like a field of its own. The window whose
nuclei have the middle size gives the scale, and the whole field is detected once at it. The record holds the windows
with all their detections. Earlier protocols have no result for such a field: they estimate the size on the whole field and
detect it in tiles, too.

These three values (15 px, 20 px, three times) were set on development images only: crops of 37 images of S-BSST265 and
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
  acquisition batches, a single storage dtype, no condition-confounded batches;
  nuclei with saturated pixels in the nucleoplasm are counted). Saturation in the nucleolar union is not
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

Adopted cells, drawn by hand or found by Cellpose, stay adopted with their corrections
when other nuclei are adopted. The detection of cells does not read the nuclei (only that
of nucleoli leaves out candidates as large as a nucleus), so their outlines and raw values
do not depend on them. For Cellpose cells the recipe names the nuclei that were adopted at
the time: they are used to record the overlaps and, with an automatic background, are kept
out of the background region. Overlaps and corrected values therefore belong to the nuclei
that the recipe names. Nucleoli and nucleoplasm are drawn within the nuclei, so they are
adopted only with the nuclei they were found in.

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
| Live comparison | `POST /v1/workspaces/{wid}/live-comparison` | Comparison 3.0.0 of an [experiment 2.0.0](#experiment-design-200-2026-12-25) as the screen has it, over the results it is given, answered in the same request; the same numbers, reasons and sentences (`legend`) as a saved comparison, without its ledgers. The request names the images that the researcher left out (`left_out`), and `legend` has the sentences of the saved comparison about the tests, how the images were taken, and what was left out and corrected. No result is stored. While only the limit between positive and negative nuclei moves, nothing is read again (15,000 nuclei: 0.1 s). Compared are the images that were detected with the same settings and measured in the same way as most, their colours said to show the same; the others are named (`measured_otherwise`), as are those without values (`without_result`). Measures that need the outlines (nuclear shape, nuclei chosen by a gate) and everything inside the nuclei (nucleoli, nucleoplasm) are left to the statistics job (`live_comparison_unsupported` stands in the place of their answer; the others are answered) | New route |
| Acquisition record | `acquisition-record/1.0.0` | Additive `image_info.acquisition`; `GET /v1/workspaces/{wid}/acquisition` | Not part of an image's identity; absent in earlier snapshots. `digital_gain`, `light_power`, `pinhole_um` and `scanned` are left out where they are not known, as in every record before 2026-12-25 |
| Comparison estimates | `comparison-estimates/1.0.0` | Opt-in `estimates` on common-statistics 2.x comparisons with one contrast | Absent from historical requests and results |
| Unresolved-nucleoli policy | `unresolved-as-missing/1.0.0` | Opt-in `compartment_missing` on cohorts and reviews of nucleolar/nucleoplasm revisions; comparisons and descriptions | Absent from historical requests, review records and results; without it every parent must be a candidate |
| Raw measurement with the [background level](#background-level-200-2026-12-25) | Policy 1.3.0 (`raw_intensity`), protocol 3.0.0; `cytellect-background-level` 2.0.0 | New analyses: the values of policy 1.1.0 with the level of every colour beside them (`background_level.py`) | Policy 1.1.0 unchanged and still accepted; an analysis that began with it keeps it. Measurement protocol 4.0.0 and its background 1.0.0 unchanged |
| Raw measurement with [the ring around a nucleus](#the-ring-around-a-nucleus-100-2026-12-26) | Policy 1.4.0 (`raw_intensity`), protocol 3.0.0; `stain-ring/1.0.0` | New analyses that the server plans, region set `nuclei` | Policies 1.1.0 and 1.3.0 unchanged and still accepted; an analysis that began with one keeps it and has no rings |
| [Positive nuclei by settings](#positive-nuclei-110-one-limit-for-images-that-were-taken-alike-2026-12-26), [the place of a stain](#the-place-of-a-stain-100-2026-12-26) | `positive-nuclei/1.1.0`, `stain-place/1.0.0` | Comparison 3.0.0, for a request that names them: `gate_protocol` `positive-nuclei/1.1.0`, `place`, metric `log2_nucleus_over_ring` | A request without them is answered as before; positive nuclei 1.0.0 unchanged |
| [How brightness is decided](#how-brightness-is-decided-100-2026-12-25) | `brightness/1.0.0` | Every brightness of a comparison 3.0.0, and the brightness by which it judges nuclei (`experiment_comparison_brightness.py`) | Comparisons 1.0.0 and 2.x and descriptions show the values that were measured |
| [Positive nuclei](#positive-nuclei-100-2026-12-25) | `positive-nuclei/1.0.0` | A `positivity` of `positive_fraction` and `positive_count` (`gate_protocol`, `channel_id`, `shift`, `negative_control`) in a comparison 3.0.0 and its live answer (`experiment_comparison_positive.py`) | GFP and channel gates unchanged; other requests refuse it (`positive_nuclei_comparison_3_required`) |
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
- **What was read before** (`before` of a channel: exposure, gain, binning, detector) is kept beside the new values where it is something else.
  Comparisons 2.x and the overview of a workspace go by it alone, because in 2.x any setting that differs takes the P value away, also
  between days that hold both groups. So no P value is lost to what is read since, and old and new imports of one kind of file are the same.
  Comparisons 3.0.0 use the new values and weigh them. In 280 pictures of the files of all makers named here the old values are
  those of the earlier code, and 432 comparisons 2.1.0 over their records have the same settings, warnings and P values.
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
decides, not the spec version. (2026-12-25) Of the stains and of what is adopted or excluded, only the run's own fields
count (`same_for_fields`): an analysis grows over several days, and saving the stains of a new image neither closes the
candidates of the others nor stops a run that is under way. A change in one of the run's fields refuses the run
(`channel_assignments_changed`, `workspace_selection_changed`); a step still waiting fails for that field alone.
(2026-12-21, plan §13.14 of fast and intuitive analysis) A later run reuses one step of an
earlier run when that step finished and its own request is the same: the recipe with its parent revisions, the measurement
policy, the backgrounds and the field's channel assignments, and both runs found the field with the same adopted results
and exclusion (until 2026-12-25: the whole selection). A step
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
(`selection.saturated_observations`; for every group, with those of which it cannot be known, `selection.saturation`). A unit without any value is named (`units_without_value`).

**Which values are compared** is decided once for every two groups, in `compare_units`; tests, n, sizes and sentences are read
from this decision. For three units, then for two, then for one, the first of these that holds:

1. At least so many units hold both groups: these units alone are compared, within each unit. The difference is the mean of the
   differences in the units, which anybody can calculate by hand.
2. A third group joins the two (`through`): A beside the control on three days, B beside it on three others. The changes from the
   control to A are compared with those from the control to B. The third group is the one that most units of both hold as well, of
   equal ones the first of the figure; it is not near zero, and was taken like the other in every one of these units. Not for one value, nor for tests of ranks.
3. Both groups have so many values: all of them are compared as independent. Where the settings of the microscope forbid this, the
   next smaller number is tried.

A further group can only join two that could not be compared within units; it changes neither the values nor the P value of any other
difference. Asking for P values from two units (`p_from: 2`) adds P values and changes nothing else but the
adjustment for their number. Units that hold only one of two groups are not used for their difference, however many they are: if the control has later, brighter experiments, comparing all values side by side can turn an increase
into a decrease.

**The scale** is one on which values spread alike at every level, and is the same for the difference, its interval and its test
(`method_settings.scale`): the natural logarithm for amounts (brightness, size, shape, number, density), so that a difference is
a ratio; the arcsine of the square root for proportions; log2 ratios as they are. A group is **near zero** if one of its values is
not above zero, or is below a tenth of the mean of the group: ratios to it say nothing. It is compared by the plain values. Two
groups that are far apart, but not near zero, are compared on the logarithm however large the ratio is.

**The test** of a difference rests on the spread of its own values, never on that of other groups:

| Values compared | Difference of two groups | All groups together |
|---|---|---|
| within units | paired t test | analysis of variance with the units as blocks, over the units that hold all groups, with the Greenhouse–Geisser correction |
| through a third group | Welch t test between the changes from that group to one and to the other | none |
| as independent | Welch t test | analysis of variance of Brown and Forsythe, with Mehrotra's degrees of freedom |

These are the tests that statistics programs give when equal spreads are not assumed, so every P value can be calculated again from
the two groups by a t test that everybody knows. Why no common spread is used is explained below.

- A P value needs three units in both groups, or two when the researcher asks (`p_value.from_two` says that this would add one).
  The differences that the request names, every group against its control, or the two groups there are, are tested. P values are
  Holm-adjusted for their number; intervals are not.
- All groups with three units (fewer than three such groups: with two) are also tested together, if every two of them are compared
  in the same way and on the same scale, within units if enough units hold all of them, and none only through a third group. Otherwise there is no such test, and nothing is said:
  nobody asked whether the control of one cell line equals the drug of another.
- **Few cells.** No positive cell among 20 is not a precise 0%. Three units that all show it do not spread, and a t test takes them for
  certain. A proportion of positive cells, a number of cells per image and a density are therefore never taken for more precise than
  chance in counting allows (`counting_error.py`). The binomial or Poisson distribution gives, for the cells that were counted, how far each value lies
  from its rate on average on the scale of the comparison, and its variance. This is done twice: as if the groups had one rate in
  common (within units one in each; as independent one in all), and with the rate of each group (half an event is added, because none
  found is not known to be none), since the smaller of two different numbers is known less well than the common one. A third
  group has its own rate. P is not smaller than that of a difference which exceeds the first by so many of these standard errors
  (normal distribution), the larger P of the two counts, and the interval is not narrower than either on both sides. So P < 0.05 and an
  interval without "no change" still go together. All groups together have one rate (chi-squared). Methods name this rule; where counting
  gives the P value, the legend names it in place of the t test, and Methods name both, with the statistic of counting
  (`method_settings.chance_in_counting`).
- The researcher can ask for tests of ranks (`method: rank`: Wilcoxon, Mann–Whitney, Kruskal–Wallis, and Friedman over the units that
  hold all groups). With three units within experiments their P value is never below 0.25, with four 0.125; legend and Methods say
  this in place of "did not differ".
- A difference without a P value has its reason in `method_settings.withheld` (taken differently) or `untested` (too few units, or
  values or changes that are all the same), and takes the P value of no other with it.

**The size** (`change`: `kind`, `value`, `low`, `high`) carries the difference and its 95% interval back from the scale of the test.
The interval leaves out "no change" exactly when P < 0.05 before the adjustment. It is null where the two were taken differently.

| Values | Written as |
|---|---|
| amounts, log2 ratios | percent; from a ratio of 2 on, "times" |
| proportions | percentage points, at the mean of the second group |
| a group near zero beside one that is not | the plain difference in percent of the other group's mean |
| the second group near zero | the plain difference in its unit |

`mean_a` and `mean_b` are the plain means of the values compared. The error bars are the 95% intervals of the group means. Within units they overlap widely
beside a small P, because they also hold what differs between the units; the legend says so. Intervals within units are not drawn: they
assume that all changes spread alike, and are easily read as those of the groups. The line of a group in the figure (`means`) is the plain mean of
the values drawn full, and n their number: those that a comparison rests on, or all in a group without one. Others are drawn pale and
named with the reason (`units_not_compared`). Two lines can stand the other way round than their difference, because a group also has
values in other units, or because the difference is one of logarithms; legend and Methods say which, and the bracket shows the size
beside the P value. A brightness from which no background was subtracted holds the background in both means; Methods say which one
was measured.

Saved numbers have twelve significant digits. Sums are exact, but logarithms and the tails of the t and F distributions differ in
the last digits between processors; the export compares recalculated and saved results number by number. Everything that is saved is
in the order of the request.

**A brightness** is measured as it is and compared as [the next section](#how-brightness-is-decided-100-2026-12-25) decides for
all compared images together: above the background of every image, or of none; divided by the exposure where only that differs;
along Z as light per micrometre. The request names the measure (`mean`, `median`, `integrated`); `*_corrected` asks for the
corrected values of the tables as they are. The background of an image is what its table
records: the median of the place that the researcher outlined (protocol 1.0.0), the
[level](#background-level-200-2026-12-25) (policy 1.3.0) or the automatic candidate (4.0.0). `brightness` of the result holds
the decision with the background and the factor of every image, and `observation_ledger` the measured value (`measured`) beside
the compared one (`value`); a value of an image that is not compared has none. The unit is `a.u.`, `a.u. × pixel` for a sum over
a region, and `× µm` behind it for stacks above their background.

**Positive nuclei** (`positive_fraction`, `positive_count` with `positivity: positive-nuclei/1.0.0`) are judged by the mean
brightness inside the nucleus, as it is compared, with one limit for all groups of an experiment
([rule](#positive-nuclei-100-2026-12-25)). `positive` of the result holds the limits, before and after the slider, and the
histograms, `nucleus_ledger` (`positive-nuclei.csv`) every nucleus with its brightness. Nuclei that are excluded or have no
value are not judged. Those with saturated pixels are, and are counted for every group (`selection.saturation`): their brightness is too
low by an unknown amount.

**How the images were taken.** What the files record is compared for every two groups: for a brightness and for nuclei that are
judged by it the settings that the decision about the brightness leaves (`settings_left`: an exposure that was made up for is none
of them); for the gates and the ratio of two compartments the exposure, gain, light, pinhole, binning, detector and objective; the size
of a pixel for everything counted, measured in pixels or read from the outline of a nucleolus; the area that an image shows for a count
per image (within 5%); the type of the numbers (8 or 16 bits, whole numbers or fractions; of a stack that of its planes) for a brightness.
Exactly the images behind the difference are judged, each by all of these settings together (`acquisition_record.py`, `completed_records` and `taken_alike`): looked
at one by one, two settings can seem alike although no two images were taken alike. A setting that a file does not record
contradicts nothing: two incomplete records match on the settings that both hold.

What counts is whether the difference can come from the settings (`experiment_comparison_images.py`). Two numbers are worked out from
the images of each unit, every image counting the same: by which factor the mean recorded exposure times of the two groups differ, and
which part of the images of one group would have to change their other settings (gain, binning, detector, objective, size of a
pixel) for the same mixture in both, that is half the sum of the differences between the parts of each combination, weighted
by the light that they gathered where all exposure times are known. Both are averaged over the units with their direction,
because what goes one way in one unit and the other way in the next makes the values spread, and no difference. A single unit does so
as well, whatever its factor: one unit, the one that helps most, counts as taken alike. The exposure does not count for ratios of two
brightnesses of one image, nor for values that were divided by it (`Taken(exposures=None)`).

| The two groups were taken | Result |
|---|---|
| on average alike to 5% of the exposure (as independent 10%) and 15% of the images | compared; a unit that differs by more than 10%, or a quarter of the images, is named (`settings_differ_in_units`, `settings_differ_in_part`, `pixel_sizes_differ_in_part`), below that nothing is said |
| less alike than this, whichever single unit counts as alike; or a single unit that is less alike | not compared: no P value, no size; the difference may come from the settings (`settings_differ`, `pixel_sizes_differ`) |
| with one threshold for images that hold different types of numbers (`value_types_differ` of the gate) | nothing is compared (`threshold_types_differ`): which nuclei are positive was decided on two scales. A threshold given by hand is one number, and withholds only the pairs whose own images hold more than one type. A limit of [positive nuclei](#positive-nuclei-100-2026-12-25) is found in every experiment from all its images: within the experiments it is enough that each of them holds one type, as independent all have to |
| as images of different types of numbers (8 and 16 bits, whole numbers and fractions) within a unit | not compared (`storage_differs`) |
| as images of different types in different units, as independent | a brightness is not compared (`storage_differs`): its numbers have no common unit. A proportion, a number, a size or a ratio is |
| as images of different types in different units that hold both groups | compared by the ratios within the units, and said for a brightness (`acquisition.types_differ_between_units`). A group whose values lie on more than one scale is drawn without a mean and without a box, an outline or a histogram (`acquisition.without_mean`), and no result, answer or table holds such a mean (`mean_missing_reason`). A group near zero, judged among the values of one type, has no ratios: it is not compared (`storage_differs`) |
| the brightness of the nuclear stain itself, with different nuclear stains within a unit, or in different units as independent | not compared (`nuclear_stains_differ`) |
| the same, with one stain in every unit and both groups in the units | compared by the ratios within the units, and said (`acquisition.nuclear_stains_differ_between_units`); a group with several of them is drawn without a mean, as with several types |
| on entirely different days (`days_differ`), or without any record beside groups that have one (`not_recorded`) | compared, and named |

**The type of the numbers** (`acquisition_record.py`, `number_type`; the same in 2.x) is that of the file. Fractions are one type, of 16, 32 or 64
bits. A colour of 8 bits that is stored with 16, because another colour of its file has them, still goes to 255: it is of 8 bits
(`recorded_bits`). A sum along Z has the type of the sum.

Two images of fractions can lie on different scales all the same, such as one divided by its largest value beside one that was not. One sign
is said in Methods and in the legend (`acquisition.scales_may_differ`, 2.1.0 and 3.0.0, for a brightness): some images hold only values from 0 to 1, and
the background of others (the lowest hundredth of the pixels) lies above 1. An import notes both for every colour of fractions
(`value_ranges`); of images imported before nothing is said. It withholds nothing, because it can be wrong and can miss:

| Public images on disk | Sign |
|---|---|
| 281 planes, each beside itself divided by its largest value (other scale) | seen in 157; in none of them once the background is subtracted |
| Ratio images of the two colours of 95 fields (one scale) | 6 lie wholly from 0 to 1, and in 6 others the background lies above 1: side by side these would give a false sign |
| 21 planes of fractions, as their authors saved them | one lies from 0 to 1 (phase contrast), 15 have a background above 1; none beside another in the same colour |

**Values that were taken with other settings** are marked (`other_settings` in `unit_summary`; drawn hollow) and never left out
by themselves. In an experiment that holds several groups these are the values of both groups that differ there; among animals
that hold one group each, those that were taken in another way than most (every animal counts the same), by more than 10% of the
exposure or a quarter of the images, or at all where none differs so much.
`without_other_settings` holds the wanted differences without them, calculated anew. Where two groups are not
compared because of their settings, nothing is marked.

**About the images themselves** two lines are added. `exported_pictures` counts pictures that were made for looking at (red,
green and blue in a format of pictures, any JPEG): their brightness may have been changed when they were written.
`exposure_differs` names the experiments whose exposure lies more than 10% from the usual one (the legend lists every exposure);
for positive nuclei it is not said, because every experiment has its own limit. The order of the lines is n, `one_population`, `control_without_nuclei`, `limit_unconfirmed`, `few_positive`,
the types of the numbers, settings and pixel sizes, exported pictures, exposure, days.

Nothing is passed over in silence: what differs on average over all units, none counted as alike, is said in the legend and in Methods with its
direction, also for groups that are compared (`acquisition.shifts`): an exposure time that is more than 2% longer or shorter, and other
settings in more than 5% of the images where no unit is named for them. It withholds nothing and adds no line on the screen.

Nothing is left out by itself: the researcher can leave out the units that differ, and the P value comes back. A third group joins two
others only through units that would not be named. How often P < 0.05 comes from the settings alone, and how often no P value is given (10,000
studies for each line; SD 0.12 of a value, 0.17 of a change; three, four and six experiments):

| Taken | 3 | 4 | 6 | Each group its own: 3 | 4 | 6 |
|---|---|---|---|---|---|---|
| alike | 5.3% / 0% | 5.0% / 0% | 4.9% / 0% | 4.1% / 0% | 4.0% / 0% | 4.8% / 0% |
| exposure 2% longer in two | 5.5% / 0% | 5.0% / 0% | 4.9% / 0% | 4.0% / 0% | 4.0% / 0% | 4.8% / 0% |
| one image of ten at 120 ms in two | 5.5% / 0% | 5.0% / 0% | 4.9% / 0% | 4.0% / 0% | 4.0% / 0% | 4.8% / 0% |
| 5 and 5 images against 5 and 6 at two exposures | 5.8% / 0% | 5.7% / 0% | 6.8% / 0% | 4.1% / 0% | 4.1% / 0% | 5.2% / 0% |
| automatic exposure within 5%, three images | 5.2% / 0% | 5.1% / 0% | 4.8% / 0% | 4.1% / 0% | 4.0% / 0% | 4.8% / 0% |
| automatic exposure within 20%, three images | 4.6% / 5% | 4.3% / 5% | 4.4% / 4% | 4.0% / 0% | 3.9% / 0% | 4.6% / 0% |
| one of two gains by chance, four images | 2.6% / 14% | 3.1% / 8% | 2.7% / 8% | 3.1% / 9% | 3.2% / 10% | 3.9% / 8% |
| exposure 5% longer in all | 6.4% / 0% | 6.8% / 0% | 9.7% / 0% | 4.1% / 0% | 4.2% / 0% | 5.5% / 0% |
| exposure 10% longer in all | 0.0% / 100% | 0.0% / 100% | 0.0% / 100% | 4.5% / 0% | 5.1% / 0% | 7.2% / 0% |
| twice the gain in one image of ten in all | 9.5% / 0% | 12.3% / 0% | 20.3% / 0% | 4.5% / 0% | 5.1% / 0% | 7.2% / 0% |
| twice the gain in three images of twenty in all | 14.2% / 0% | 20.5% / 0% | 37.1% / 0% | 5.2% / 0% | 6.5% / 0% | 9.9% / 0% |
| twice the gain in one | 0.3% / 0% | 0.8% / 0% | 1.4% / 0% | 2.6% / 0% | 3.4% / 0% | 4.3% / 0% |
| exposure 20% longer in two | 0.0% / 100% | 8.1% / 0% | 7.8% / 0% | 4.6% / 0% | 4.6% / 0% | 5.2% / 0% |
| twice the exposure in two | 0.0% / 100% | 0.0% / 100% | 0.0% / 100% | 0.0% / 100% | 0.0% / 100% | 0.0% / 100% |

A limit for each unit (10% or a quarter, in at most one unit) was tried as well. It withheld the P value in 35 to 64% of the studies with
automatic exposure within 20%, where nothing is wrong, and let small differences that all go one way pass (10% in every unit: P < 0.05
in up to 20%). Just below the limits the settings alone still raise the rate, to about 9% for an exposure 5% longer in all six units, and
more for a part of the images with a much higher gain. Why one unit can differ and two cannot, for a factor of 1.5 to 4:

| Units | Rate of P < 0.05 from the settings alone, within units: one / two / three differ | As independent: one / two / three |
|---|---|---|
| 3 | 2.6% / 8.3% / 100.0% | 3.1% / 8.1% / 91.7% |
| 4 | 3.1% / 7.6% / 32.9% | 4.1% / 8.6% / 38.6% |
| 5 | 3.6% / 7.6% / 24.0% | 4.2% / 8.5% / 27.2% |
| 6 | 3.7% / 8.2% / 21.4% | 4.6% / 8.4% / 23.6% |

(No other difference; one group 1.5, 2, 3 or 4 times as bright in these units, the highest of the four rates.)

`acquisition.differences` names the groups of the differences that were asked for.

**The threshold of a positive nucleus** can be set by the researcher, by the distribution of the images or by a control
without the primary antibody. Versions 2.x test a positive number or proportion only with the last one. Version 3.0.0 tests
all of them ([design](drafts/researcher-flow/plan.md) §4: one threshold for all groups of an experiment), and the legend and
Methods say how the threshold was set.

**What the researcher left out and corrected** is in `record`: the images left out, by their experiment, by their group where the
experiment is not known, and by their number alone where neither is; the images with outlines corrected by hand; and the detector of the
nuclei. Methods always say it, the legend where there was something. That there was nothing is said only where it is known: a set of
results is made of every image of the workspace that was not left out, and any other analysis can hold a part of the images for a reason
that it does not record (`left_out_complete`; absent in results that were saved before 2026-12-27, which are calculated again in their own form). The live comparison is told by the request which images are left out (`left_out`).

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

**Why every difference has its own spread.** Three experiments say little about how much values spread, and the other groups of a
figure could say more. The first draft of this version therefore used the spread common to all groups, as the classical analysis of
variance does. This finds more differences where all groups spread alike, and invents differences where they do not: a common spread
is too small for the groups that spread most. Nobody can see from three values whether groups spread alike, so the ways were compared
by simulation (`scripts/simulate_group_tests.py`, 20,000 studies for each line). The values of one experiment share a factor (SD 0.3 of
the logarithm), each value has one of its own (SD 0.12), and the noise of the background is 2 where the control is 100. The rates are
those of P < 0.05 before the adjustment.

| Four groups, three experiments that hold all of them | The two alone (used) | The larger of both spreads | Common, unless an F test finds that the two spread more | Shrunk towards the common one | Common |
|---|---|---|---|---|---|
| +40% found, all spread alike | 46% | 52% | 77% | 72% | 80% |
| no difference, all alike | 5.1% | 2.8% | 5.0% | 3.5% | 5.2% |
| no difference, one of the two 3 times as wide | 5.1% | 5.9% | **12.6%** | **9.6%** | **13.8%** |
| no difference, one of the two 10 times as wide | 5.2% | 5.7% | **18.4%** | **14.7%** | **20.6%** |
| no difference, both 3 times as wide | 5.0% | 5.2% | **11.5%** | **9.0%** | **13.4%** |
| no difference, one of six groups 3 times as wide | 5.1% | 6.5% | **14.9%** | **9.0%** | **17.8%** |
| no difference, both at a fifth of the others | 4.8% | 3.7% | 6.6% | 4.7% | 7.1% |
| +40% found, 40 figures with spreads of any size, 3 / 4 experiments | 43% / 63% | 42% / 58% | 57% / 69% | 54% / 67% | 60% / 71% |

Every way that finds clearly more also finds clearly more that is not there. A test for equal spreads before the comparison does not
help, because with three values it rarely sees the difference ([Zimmerman 2004](https://doi.org/10.1348/000711004849222)). The larger
of both spreads keeps the error near 5% and gains six points, but only where all groups spread alike; where they do not, it finds
less than the two alone, because one restless group hides the differences of all others. So the simplest way is used: the two alone.
It is also what is recommended for differences within experiments ([Maxwell 1980](https://doi.org/10.3102/10769986005003269),
[Boik 1981](https://doi.org/10.1007/bf02293733)) and between independent groups ([Ruxton 2006](https://doi.org/10.1093/beheco/ark016)).
**The price:** with three experiments and groups that spread alike, a difference of 40% is found in 46% of the studies instead of 80%.
A fourth experiment brings it to 74%, a fifth to 90%.

What the calculation of the product finds:

| The two compared, beside two others at 100 | Experiments | +40% found | Not there |
|---|---|---|---|
| both at 100 | 3 | 46.4% | 5.2% |
| both at 100 | 4 | 74.1% | 4.9% |
| both at 100 | 5 | 89.9% | 5.1% |
| both at 100 | 3, each group its own | 12.2% | 3.6% |
| both at 100 | 4, each group its own | 20.7% | 4.2% |
| both at 100 | 5, each group its own | 28.8% | 4.2% |
| both at 33 | 3 | 40.8% | 5.1% |
| both at 20 | 3 | 33.7% | 5.0% |
| both at 10 | 3 | 19.6% | 4.4% |

| No difference, three experiments; spreads wider | Within units: difference / all groups | As independent: difference / all groups |
|---|---|---|
| none | 5.2% / 0.9% | 3.6% / 2.6% |
| one of the two, 3 times | 5.2% / 2.5% | 3.8% / 2.8% |
| one of the two, 10 times | 5.2% / 5.0% | 4.2% / 3.6% |
| both, 3 times | 5.2% / 1.7% | 3.5% / 2.9% |
| another, 3 times | 5.2% / 2.5% | 3.6% / 2.8% |
| another, 10 times | 5.0% / 4.9% | 3.4% / 3.7% |
| one of six, 10 times | 5.2% / 4.8% | 4.2% / 3.2% |

The test of all groups uses the corrections of [Greenhouse and Geisser 1959](https://doi.org/10.1007/bf02289823) within units, and of
[Brown and Forsythe 1974](https://doi.org/10.1080/00401706.1974.10489158) with the degrees of freedom of
[Mehrotra 1997](https://doi.org/10.1080/03610919708813431) as independent. Without them it found up to 19 or 20% where one of six groups
spreads ten times as wide. With three experiments they are careful where all groups spread alike.

The highest rates in any shape that was tried, always with values that share no experiment and do not differ between days, one group ten
times as wide and three experiments: 5.8% for a difference, and for the test of all groups 6.9% with four groups and 7.8% with six.

| No difference anywhere; groups × experiments | Any difference from the control after the adjustment | All groups together |
|---|---|---|
| 3 × 3 | 4.9% | 1.9% |
| 4 × 3 | 5.0% | 0.9% |
| 6 × 3 | 5.0% | 0.2% |
| 4 × 4 | 4.5% | 1.5% |
| 3 × 3, each group its own | 2.9% | 3.0% |
| 4 × 3, each group its own | 2.5% | 2.6% |
| 6 × 3, each group its own | 2.3% | 2.2% |
| 4 × 4, each group its own | 3.2% | 3.2% |

| Two groups, however far apart (control at 100) | Three experiments | Four |
|---|---|---|
| 11 times as bright | 100.0% | 100.0% |
| 30 times | 100.0% | 100.0% |
| a knock-down to 15% | 99.9% | 100.0% |
| to 8% | 99.5% | 100.0% |
| to 3% | 94.3% | 99.5% |
| a knock-out (nothing but background) | 82.6% | 98.8% |
| no difference, both at 100 | 5.2% | 4.9% |
| no difference, both at 10 | 4.4% | 4.3% |
| no difference, both at 3 | 4.6% | 4.5% |
| no difference, both at the background | 5.1% | 5.0% |

| Experiments of the control / A / B | Compared | +40% found | Not there |
|---|---|---|---|
| 1–6 / 1–3 | A with the control | 45.9% | 4.8% |
| 1–6 / 1–3 / B 1–6 | A with the control | 45.9% | 4.8% |
| 1–6 / 1–3 / B 4–6 | A with the control | 45.9% | 4.8% |
| 1–6 / 1–3 / B 4–6 | A with B | 35.6% | 3.5% |
| 1–6 / 1–3 / B 3–6 | A with B | 46.6% | 3.0% |

| Proportions of 400 cells, three experiments | Arcsine (used) | Plain proportions |
|---|---|---|
| 2% and 5%: found | 49.6% | 41.0% |
| 20% and 30%: found | 53.8% | 50.8% |
| 2% and 2%: not there | 5.1% | 4.2% |
| 40% and 40%: not there | 4.9% | 4.8% |
| 98% and 98%: not there | 5.1% | 4.2% |

| Positive cells, both groups the same or not: the t test alone / the rule | Cells counted | Within three experiments | Within six | As independent, three |
|---|---|---|---|---|
| 2% and 2% | 400 and 20 | 28.6% / 0.0% | 19.8% / 1.1% | 27.6% / 0.1% |
| 98% and 98% | 400 and 20 | 27.8% / 0.0% | 19.7% / 1.0% | 27.7% / 0.0% |
| 1% and 1% | 400 and 10 | 54.3% / 0.0% | 52.4% / 0.0% | 53.5% / 0.0% |
| 5% and 5% | 100 and 20 | 6.7% / 2.5% | 7.2% / 2.4% | 5.2% / 2.8% |
| 30% and 30% | 400 and 10 | 5.2% / 0.5% | 4.5% / 0.8% | 4.0% / 0.8% |
| 2% and 2% | 400 and 400 | 5.3% / 1.5% | 5.1% / 2.6% | 3.5% / 2.5% |
| 30% and 30% | 400 and 400 | 4.8% / 2.9% | 4.8% / 4.0% | 3.3% / 3.3% |
| 2% and 30% | 20 and 20 | 68.1% / 67.9% | 99.8% / 99.8% | 83.2% / 83.0% |
| 2% and 30% | 400 and 20 | 80.7% / 80.7% | 100.0% / 100.0% | 79.3% / 79.2% |
| 2% and 10% | 400 and 50 | 50.9% / 47.5% | 94.3% / 93.7% | 52.0% / 48.4% |
| 2% and 5% | 400 and 400 | 49.4% / 49.1% | 98.2% / 98.2% | 40.5% / 40.3% |
| 20% and 30% | 400 and 400 | 54.5% / 54.4% | 98.9% / 98.9% | 24.1% / 24.1% |

| Cells per image, both groups the same: the t test alone / the rule | Images | Within three experiments | As independent, three |
|---|---|---|---|
| 0.3 | 20 and 1 | 18.4% / 0.0% | 18.4% / 0.1% |
| 1 | 20 and 1 | 8.1% / 0.7% | 5.3% / 1.2% |
| 3 | 5 and 2 | 4.9% / 0.6% | 2.9% / 1.6% |
| 100 | 3 and 3 | 5.1% / 4.3% | 3.7% / 3.7% |

(10,000 studies for each line of these two tables and of that about the settings.) In trials over proportions of 1 to 99%, 10 to 400 cells and
three to six experiments, equal and unequal, the highest rate was 4.8% (through a third group 4.0%, all groups together 2.4%), and
for 0.1 to 100 cells per image 5.1%; without the rule it was 63%.

| True proportions, cells | Intervals that hold the true difference: t test / one common rate / the rule, three experiments | Six |
|---|---|---|
| 2% and 30%, 20 and 400 | 69% / 85% / 94% | 78% / 81% / 90% |
| 2% and 10%, 20 and 400 | 68% / 99.8% / 99.8% | 78% / 96% / 96% |
| 5% and 15%, 20 and 400 | 94% / 96% / 96% | 92% / 94% / 97% |
| 30% and 2%, 20 and 400 | 95% / 99.8% / 99.8% | 95% / 99.9% / 99.9% |

(6,000 studies; within experiments, without differences between days. The rate of each group costs power only where few cells meet a
small difference: 5% against 15% with 20 and 400 cells is found in 11.5% instead of 14.7% with three experiments, 81% instead of 86% with six;
30% against 2% as often as before.)

**Real spreads are wider than these.** In the one registered public experiment with four groups in three experiments, the changes from
the control have standard deviations of 0.14 to 0.4 of the logarithm; the simulations above have 0.17. A difference of 40% is
then found less often than in 46% of the studies.

**Known limits.** Chance in counting takes every cell for itself. Positive cells that lie in clumps are known less well than their number
says: with a true 5% in both groups, 400 and 20 cells, and strong clumping (correlation 0.3 in groups of ten cells), 16 to 19% of the studies
find a difference (the t test alone 24 to 27%). Nuclei that lie evenly spaced, as in a confluent layer, are known better: with 30
of them in each experiment and half the spread of chance, 25% fewer are found in 23% of the studies of three experiments instead of 50%;
with 180 there is no loss. Settings that no file records cannot be judged: groups with other settings are then compared like all others,
and only groups without a record beside groups that have one are named. Three differences of three groups that rest on different
units (A − B, B − C, A − C) need not add up; each states its own n.

### How brightness is decided 1.0.0 (2026-12-25)

`brightness/1.0.0` (`brightness.py`; [design](drafts/researcher-flow/plan.md) §4) decides for one colour, from the background
found in every compared image and from the settings that the files record, how the measured values become comparable. It
reads no pixel. The compared brightness of a region is `(measured − background) × factor`, for a sum over a region
`(sum − pixels × background) × factor`.

- **Crowded images.** Where nuclei and their surroundings (8 px) leave little place free, the darkest one holds light of the cells. When the background was found in
  less than 40% of the blocks of an image (`blocks_used` of [its record](#background-level-200-2026-12-25), without the empty
  ones), the image takes the middle background of the images beside it that show more: images of the
  same experiment, taken with the same settings. But light of cells makes no level lower: when the levels of all crowded images lie below
  those of all the others, the background of the others is really higher, and every image keeps its own. Where there is none, its own is subtracted and the legend names how many images
  that are (`crowded`). Without this, a treatment that thins the cells makes a difference of the background. Pieces of 256 px of
  public images against the open pieces (40% or more) of the same picture; error of the found background in percent of the brightest nuclei:

  | Free part | Pieces | Too high by more than 10%, before | Now |
  |---|---|---|---|
  | Nuclear stain, below 20% | 2,532 | 4% | 0% |
  | Nuclear stain, 20 to 40% | 1,102 | 6% | 0% |
  | Other colours, below 20% | 96 | 39% | 0% |
  | Other colours, 20 to 40% | 220 | 23% | 0% |

  The bound was chosen on these pictures; there is no separate set. 25 and 7 pictures hold no open piece: nothing makes up for it there.

  500 simulated studies without a difference in the signal (one group crowded, the other open, four experiments, a P value below 0.05). Taking
  always the middle one of the others found a difference in 94 and 100% of the third and fourth row, taking the lower of the two in 33% of the first:

  | Signal; spread of the backgrounds from image to image; images of each group | Really different | Found | Mean change |
  |---|---|---|---|
  | 50; 10; 10 and 10 | nothing | 5% | 0% |
  | 50; 10; 5 crowded and 1 open, or 1 and 1 | nothing | 5%, 8% | +5%, +12% |
  | 100; 5; 5 and 5 | background of the open images 20 higher | 5% | −1% |
  | 100; 5; 5 and 5 | the same, 40 higher | 6% | 0% |
  | 100; 5; 5 and 5 | the same, 10 higher | 16% | −5% |
  | 100; 5; 5 and 5 | light of cells, 30, in the crowded images | 5% | 0% |
  | 100; 5; 5 and 5 | both: 20 higher and light of 10; 40 and 20 | 66%, 96% | −15%, −21% |

  When both happen at once, the software cannot see it, and the difference is wrong. So it is when a single crowded image lies as high as the open
  ones and the others below them: all then take the background of the open images, and with 5 and 5 images and the open background really 20 or 40 higher
  such studies find a difference in 93 and 100% (mean change −20% and −40%). Keeping the own level of each image that lies below the middle of the open ones by more than their range was tried (at least five
  open images): 11% instead of 99% in such a case with 10 crowded images, but 23% instead of 19% where the background of the open images is really a little lower. It was not taken.
  In the EBOV organoids (Zenodo 17586960) the one crowded image has a level of 82 and the open
  ones beside it 305 to 460: it keeps its own.
- **A colour with another ID in some images** is read under the ID that it has there ([one colour of many images](#values-of-any-type-any-number-of-channels-any-size-2026-12-25)): its background, settings, saturation and pixels. Images without it
  take no part, neither in this decision nor in the limits between positive and negative nuclei, and the result names them.
- **All images above their background, or none.** An image without a level of its own gets the middle one of the images of the
  same experiment that were taken with the same settings. When one is still missing, all values stay as recorded
  (`basis: "as_recorded"`), because a mixture would compare a corrected with an uncorrected image.
- **Exposure.** When the exposures of a camera differ, what lies above the background is multiplied by the usual exposure
  divided by that of the image. The usual one is that of most images. It is never done without a background, for exported
  pictures, or when an exposure is not known; then the exposure is a setting that differs. A file that lacks its exposure
  gets that of its experiment when all others there agree.
- **Only the exposure of a camera is divided by.** Every image has to say that it was no scanner (`scanned: false`: the kind of microscope in
  CZI and OME, the settings of a camera in LIF, the kind of microscope in ND2 or a binning without any line about a laser or a pinhole, MetaMorph). Where a file does not say it, the exposure is
  one of the settings that are left. So it is with every record from before 2026-12-25, none of which says it: images of a camera that were
  imported before with several exposures are compared as they are, and the difference is named.
- **A scanning microscope has no exposure** (`scanned`). It writes the time of the whole image, and the light of a pixel does
  not grow with it. In Zenodo 7950222 (Nikon A1, ND2) the files of one experiment say 3 s for one group, whose colours were
  scanned one after the other, and 1 s for the others, which earlier records hold as their exposure; the nuclear stain is equally bright in both (median 0.8 to 1.1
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
every experiment, from the nuclei of all its groups together. A nucleus is positive when it is brighter than the limit; equality is negative. The gates of earlier versions keep their meaning.

**The scale** is `asinh(x / c)`, logarithmic above `c` and linear around zero, with `c` the absolute brightness of the darkest
hundredth of the nuclei, at least a hundredth of the distance from there to the brightest hundredth.

**Two populations.** The nuclei are smoothed on this scale with a normal curve of width `1.06 × 0.5 × n^(−1/5)`: nuclei of one
kind differ by about a half. Between two tops, the stretch is the part around the lowest point where the density stays below
the lowest value plus a tenth of the way up to the smaller of the highest tops on both sides. It divides the nuclei when

- its lowest density is at most half of that smaller top, and
- the smaller population is not the end of the larger one: with `s` the mean distance of the larger one's nuclei from its top
  towards the stretch (at least 1 when it lies above), `L` the length of the stretch and `m` nuclei in it, the binomial
  probability that at least `k` of `k + m` nuclei lie beyond it, each with the chance `exp(−L / s)`, is at most 1 in 10,000.
  Where no nucleus lies in it and the nuclei on both sides of it are at least fourfold apart, `L` is their distance and 1 in
  1,000 is enough: the smoothing hides how far a few nuclei really lie apart.

The limit is the middle of the widest such stretch. Fewer than 10 nuclei show no populations, and no limit lies at the background or below it: there a few outlines on dark places divide from all
nuclei, and the slider, which multiplies the distance from the background, could not reach the nuclei. When the nuclei of every
experiment divide, each has its own limit.

**One place for the others.** An experiment that divides always has its own limit. For those that do not, when a brightness means the
same in all (`comparable`), the place of the limit is looked for once, in the nuclei of all. Every experiment says only how strongly it was stained: all are
described by the same two normal curves on the scale above, each with its own share and its own factor (up to threefold; factors
near 1 are preferred as if days differed by 30%), improved in 12 turns. Each experiment is divided by its factor, and all nuclei
together are looked at. They divide as above, or, when the populations overlap, where their tops lie at least 2.5-fold
apart, the density between them is at most 80% of that at the smaller top, so few nuclei there have a Poisson probability of at
most 1 in 10,000, and more than half of the experiments show both populations themselves (at least 5% of the nuclei on each side, and
a density at the limit of at most 85% of the smaller top): else the two populations are the days. The limit of an experiment is
that place times its factor (`found_from: "all_units"`). The groups play no part, so the limit does not follow the difference
that is looked for. Without a background there are no factors.

**An experiment of nearly one kind** beside others that hold both looks the same with bright nuclei on a weak day and with dark
ones on a strong day; its factor is then a guess that can turn 97% positive into 3%. An experiment that does not divide by itself and does not
show both populations at its limit (as above) therefore keeps the limit only when half and twice that limit change its share
by at most 5 points. Otherwise it is not known, and neither is the comparison.

**Two limits are not believed** (2026-12-29), unless a control without the first antibody is there: the experiment is then not known.

- *One of another order.* Where a brightness means the same in all experiments, a limit more than tenfold above or below the median of
  the others lies inside one kind of nuclei. The dark nuclei of EdU plate 863 alone have a gap of their own at 45, where the other plates have
  1,076 and 873: 62% of a group of dark nuclei were called positive, with a P value. Days differ in their staining by much less: in
  simulated studies whose days have a standard deviation of 0.6 of the logarithm none lost its share by this bound, up to 3 of 40 by one of fivefold,
  which found no more wrong ones.
- *One with hardly anything below it.* When at most 10% of the nuclei are not above the limit, these can be the negative ones or outlines on empty
  places and debris below nuclei that are all negative: 97% positive, or none. With few positive nuclei above the limit there is no
  such doubt (pH3, caspase), and they keep their share.

Real EdU and pRb nuclei put together to known shares, two groups of 150 in three experiments, 40 studies each: how many are given a
share, and how many of these are wrong by more than 20 points.

| True shares; outlines on empty places | EdU before | EdU now | pRb before | pRb now |
|---|---|---|---|---|
| 0 / 0%; 2% | 37, wrong 30 | 7, 0 | 15, wrong 15 | 0 |
| 0 / 0%; 5% | 40, wrong 39 | 1, 0 | 37, wrong 37 | 0 |
| 2 / 5%; 2% | 40, 0 | 40, 0 | 40, 0 | 40, 0 |
| 30 / 60%; none or 2% | 40, 0 | 40, 0 | 40, 0 | 40, 0 |
| 50 / 98%; none | 40, 0 | 40, 0 | 40, 0 | 40, 0 |
| 80 / 90%; none | 40, 0 | 39, 0 | 40, 0 | 39, 0 |
| 85 / 95%; none | 40, 0 | 4, 0 | 40, 0 | 4, 0 |
| 95 / 98%; none | 40, 0 | 0 | 40, 0 | 0 |

The price are experiments in which about nine of ten nuclei or more are positive over all groups. A bound of 5% lets 7 and 8 wrong ones of the second row
through, one of 15% takes the share from nine in ten studies with 80 and 90%.

**What still has no limit**, in this order:

1. **A control without the first antibody** (`negative_control`, the name of its group). Its upper end is the least limit of its
   experiment, and of every experiment without one when a brightness means the same in all: `t + 2.326` spreads, and at least
   the brightness below which 95% of its nuclei lie; of a control that itself divides, as above, with most of its nuclei below its
   own limit, 95% of these, because the others are then positive. `t` is the brightness at the top of the density (smoothed twice as wide), the
   spread is `1.4826 × median(t − x)` over the nuclei below it, on an asinh scale that turns at `t`. Nuclei
   that make one population, or whose own limit is lower, have that end as their limit (`control`). The control is no group of the comparison and is not in the figure.
   Some nuclei of a control are often positive (EdU, Ki-67, pRb). Real EdU and pRb nuclei put together to known shares (three plates, 150 nuclei of each group and 60 of the
   control on a plate, 40 studies each; "before": 95% of all nuclei of the control):

   | True shares; positive nuclei in the control | EdU, before | EdU, now | pRb, before | pRb, now |
   |---|---|---|---|---|
   | 0 / 0%; 0% | 5% | 13% | 6% | 7% |
   | 0 / 0%; 5% | 2% | 9% | 2% | 5 / 4% |
   | 0 / 10%; 5% | 0 / 8% | 0 / 10% | 0 / 9% | 1 / 9% |
   | 30 / 60%; 5% | 26 / 53% | 29 / 59% | 27 / 53% | 29 / 57% |
   | 30 / 60%; 20% | 9 / 18% | 29 / 59% | 9 / 18% | 22 / 45% |
   | 100 / 100%; 5% | 88 / 89% | 100% | 90% | 94% |
   | 100 / 100%; 20% | 33 / 32% | 100% | 31 / 32% | 76 / 77% |
   | 100 / 100%; 40% | 16 / 15% | 93% | 16 / 17% | 80% |

   The price is in the first row: the nearer end calls more of the nuclei positive where none is. A pRb control of 60 nuclei does not always divide, and its shares then stay too low; with 300 it does. In the EBOV organoids the cells
   without virus divide in their own noise, 218 of 400 above: the end from those below it would call 23 and 90% of the nuclei positive that were seen as negative on two infected
   days, so a control with most of its nuclei above its limit is taken as a whole (none of them).
2. Otherwise **it is not known whether all nuclei are positive or none, and no share is given** (`measured: false`, `undivided`). The live answer
   (`LiveUndivided`) holds the histogram and the reason `positive_nuclei_not_divided`, on the screen 「陽性と陰性に分かれない。スライダーで境目を決める」; a job refuses
   with the same reason. `found_from: "undivided"` marks the experiments that it is about. The brightness of the same nuclei is measured all the same. Their slider starts
   at the limit that is not believed for want of negative nuclei, else at the median limit of the experiments that are known, or, without any, at the upper end of the only population. `shift` is empty until
   the researcher sets the slider. Any number, also 0 for the proposed place, is a limit that the researcher set: the shares are those
   of that limit, and the legend says whose choice it is.

**Hardly any positive nucleus.** When at most 10% of the nuclei of an experiment are positive by its limit as it was found, or none, a line and the
legend name the experiment (`few_positive`, with the share and the images that hold these nuclei, those with the most first), and nothing is
withheld: the staining can have failed on that day. With one limit for all animals they are counted together. A control that was
named and holds no nucleus with this stain is named, too (`control_without_nuclei`); it says nothing.

**Animals that hold one group each** have one limit from all nuclei together when a brightness means the same in all.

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

In this table the limit of one population (c-Fos, EBOV NP, γH2AX, Pax6) is where the slider starts; no share is given for it.

No rule is best everywhere. This one was chosen for what it does when the share of positive nuclei changes. Real negative and
positive nuclei put together to known shares, 3,000 at a time (part called positive):

| True share | 0% | 1% | 5% | 20% | 60% | 80% | 95% | 98% | 100% |
|---|---|---|---|---|---|---|---|---|---|
| EdU, this rule | (1.5) | 1.6 | 5.4 | 20.5 | 60.3 | 80.2 | 95.0 | 98.0 | (0.2) |
| pRb, this rule | (9.6) | 1.0 | 5.0 | 20.0 | 60.0 | 80.0 | 95.0 | 98.0 | (0.4) |
| pRb, Otsu | 25 | 0.9 | 4.5 | 18 | 54 | 68 | 53 | 48 | 44 |
| pRb, Otsu, logarithm | 47 | 39 | 5.1 | 20 | 60 | 80 | 95 | 69 | 66 |
| pRb, triangle | 35 | 1.0 | 5.0 | 20 | 60 | 80 | 81 | 8 | 9 |

Between 2% and 95% its limit moves by a factor of about two within the wide gap, that of Otsu into the positive nuclei. In brackets: what
the place where the slider starts would call positive, when there is one population. Such numbers are no longer given as a share. Of the EdU
and pRb nuclei in the fixture, those above the limit of their plate alone make one population on all 7 plates that hold 50, those
below it on 7 of 8; on the eighth (EdU, plate 863) the weakly stained ones divide.

**Overlapping populations** (2026-12-27). At first every experiment without a limit of its own was judged by itself. Where two
populations overlap, some experiments then divided by chance and others did not, and the limit jumped from between them to the
end of the bright one. 60 simulated studies in each row (random numbers, no images): four experiments, two groups, `n` nuclei for
each group and experiment, the populations `gap`-fold apart with standard deviations of 0.3 and 0.4 of the logarithm, days
that differ by 20% in staining. "Apart": studies whose limits lie more than 2.5-fold apart. "Error": of the share of one
group in one experiment, in points.

| True shares, gap, n | Before: called | Apart | Error | Now: called | Apart | Error | No share given |
|---|---|---|---|---|---|---|---|
| 50 / 70%, 3, 300 | 13 / 19% | 82% | 44 | 47 / 65% | 0% | 4 | 60% |
| 60 / 80%, 4, 150 | 22 / 29% | 15% | 46 | 59 / 79% | 2% | 3 | 23% |
| 50 / 50%, 3, 300 | 35 / 35% | 40% | 15 | 48 / 49% | 0% | 4 | 72% |
| 40 / 60%, 4, 300 | 39 / 58% | 0% | 3 | 39 / 58% | 2% | 3 | 0% |
| 30 / 30%, 8, 200 | 30 / 30% | 0% | 3 | 30 / 30% | 0% | 3 | 0% |
| 30 / 30%, 3, 200 | 27 / 27% | 2% | 4 | – | – | – | 100% |

"Now: called", "Apart" and "Error" are those of the studies that were given a share. The care for experiments of nearly one kind costs
shares: without it 25, 8 and 33% of the first three rows had none. What it is for (40 studies each: three experiments with 50 and 70% positive
nuclei, 150 for each group, and a fourth with 95 and 97%; staining differs by 20%):

| Populations apart | Fourth experiment wrong by more than 50 points, without it | With it | Share given, with it |
|---|---|---|---|
| 3.5-fold | 29 of 40 | 0 | 0 of 40 |
| 4.5-fold | 11 of 40 | 0 | 0 of 40 |
| 6-fold | 1 of 40 | 0 | 0 of 40 |
| 15-fold | 0 of 40 | 0 | 0 of 40 |

With 3 and 3% positive nuclei in the fourth experiment 40 of 40 are given a share at 15-fold.

Judging every experiment by its own nuclei alone, without any factor, was tried as the simpler rule. It is never wrong here either, but gives a share to
13 of 40 studies in the second row of the first table instead of 37, to 1 instead of 17 in the first row, and none for the pRb plates.

**One population is not divided.** Simulated studies with one population (60 each; broad tails, days that differ by 30% or
threefold, a treatment that makes all nuclei 1.5 or 2 times as bright) never gave a share; one that makes all nuclei three
times as bright did in 3%, as two populations. Random halves of p21, c-Fos and Pax6 never did. Of single pieces of
p21, c-Fos and Pax6 with 12 to 100 nuclei at most 0.3% were divided on average, 1% of those with 15 nuclei on the worst plate (p21). Five dark and nine 15-fold brighter
nuclei divide in 83 to 87% (never before 2026-12-27), three dark and nine bright in 4%.
100,000 nuclei take 0.02 s, one place for five experiments with overlapping populations about 0.4 s, once: the slider does not repeat it.

**What it does not do.**

- **One experiment alone, or experiments that were taken differently, have nobody to be compared with.** Dark nuclei can then divide among
  themselves: of 100 real dark EdU nuclei of one plate, drawn 60 times, a share was given 20, 60 and 1 times (three plates; the middle share 18, 24 and
  11%), of those of three pRb plates never and of plate 368 twice (34%). The share stays, and a line and the legend say that no other experiment
  confirms the limit (`limit_unconfirmed`): the histogram has to be looked at.
- **When no experiment holds a positive nucleus** they can confirm each other in the same mistake: three EdU plates with dark nuclei alone were given
  a share in 37 to 45 of 60 draws, the middle one 16 to 24%, at most 25%; pRb plates never.
- **A dark experiment whose own limit is less than tenfold away** from the others is believed: the dark nuclei of pRb plate 368 beside two whole
  plates in 5 of 60 draws (the middle share 41%), those of the other plates in 0 to 2.
- **Tell all positive from none.** Pax6, a protein that every cell makes, a dish in which every cell is infected and a stain that did not
  work give the same picture of the values: one population. The brightness of the nucleus against a ring around it (3 to 6 px
  from the nucleus) was looked at as a sign and not taken: it says where a protein is, not whether it is there. In 17
  colours of public images, cells that are all stained in the cytoplasm and the nucleus have a median of 0.99 and 1.29 (27 and 30% of
  the nuclei above 1.5), so it would call most of them negative.
- **Graded markers and small tails** (c-Fos, p21) make one population, too: the researcher sets the limit or names a control.
- **A treatment that dims all nuclei of a group** moves some of them below a common limit when the populations overlap: 3.5-fold apart and a
  quarter dimmer, a difference of 53 against 46% is found in 40% of the simulated studies, though the shares are the same. Eightfold apart it is 4%.
- Two populations less than about threefold apart, or less than a tenth of the nuclei in one that overlaps, are mostly not seen.
- Weakly stained nuclei between two populations are mostly called negative (pRb, plate 368). Of a tail that overlaps the
  negative nuclei the limit where the slider starts takes the clear part: of the c-Fos nuclei that were seen as clearly positive
  two in three, none of those without a signal.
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
Where all images were taken alike, the limits are those of 1.0.0. The classes are the combinations of settings by which
[comparison 3.0.0](#group-comparison-300-2026-12-25) decides whether two groups were taken alike. An exposure that could not be divided by
is hardly ever the same twice: times within a tenth are one setting. A request names the version (`gate_protocol`), and a saved figure
keeps the one that it was made with. The slider moves the limits of all classes together.

**In doubt no share.** Where the rule of 1.0.0 cannot tell the positive nuclei of one class, no share is given for the whole comparison
(`measured: false`), until the researcher sets the slider. A control without the first antibody settles only the class that it was taken in. A limit
that no other experiment of its class confirms is said to be so (`limit_unconfirmed`), and hardly any positive nucleus is counted for every experiment
(`few_positive`), over all its classes.

**Why.** In the E-cadherin study of Zenodo 7950222 the images of one staining were taken with six gains, four laser powers and four
pinholes. One limit for all of them fits none. Percent positive (CRISPR / DMD / healthy) in two of its three stainings, 60 images; the
third has not been looked at. **By itself the software gives no share here:** 13 of the 14 limits over nucleus and ring are not known. The
numbers are those of the place where the slider starts:

| | first staining | second staining |
|---|---|---|
| Counted by the authors | 12.9 / 0.1 / 15.1 | 9.8 / 0.1 / 4.4 |
| 1.0.0, inside the nucleus | 2.0 / 0.3 / 1.0 | 1.7 / 0.1 / 0.2 |
| 1.1.0, inside the nucleus | 68 / 51 / 12 | 83 / 81 / 4.9 |
| **1.1.0, nucleus and ring** | 17.0 / 0.7 / 4.9 | 5.9 / 0.7 / 4.8 |

In the third row a few dark nuclei divide from all the others. Such a limit is not believed, but the slider starts there.

**What it does not do.**

- **Give a share by itself for most stains.** It gives none in the six public studies tried here (E-cadherin; Ebola virus in organoids; CD8 in tumours;
  5-EU, c-Fos and cPARP in the nucleus): most of their limits lie in one population. The brightness is compared all the same.
- **Flat, dim cells are missed.** In the E-cadherin study the positive cells are flat, and their membrane lies 10 to 20 µm from the nucleus. The
  authors saw the pattern of the membranes; this rule sees how bright a cell is next to its nucleus. From the start of the slider DMD has
  almost none, as it should; how many the others have does not come out (healthy, first
  staining: 5% instead of 15%), nor which of the two has more. Single images agree badly with the counts (correlation 0.27 and 0.81).
- **A group with settings of its own.** Where most nuclei of such a group are positive, nothing tells it: no share is given, and the slider starts as if they
  were the negative ones. A brightness of other settings says nothing here, so nothing can repair that. The comparison gives no P value for groups
  that were taken differently in most experiments, and says so.

### The place of a stain 1.0.0 (2026-12-26)

`stain-place/1.0.0` (`stain_place.py`) decides once for a stain, from the nuclei of all compared images together and never by
group, whether it is in the nucleus or in the cell around it.

1. The nuclei that have the stain: the brighter of inside and ring lies above the limit of
   [positive nuclei](#positive-nuclei-100-2026-12-25), and at least the brightest tenth, no fewer than 10.
2. The ratio: the median of their insides over the median of their rings, above the background. 1.8 or more: in the nucleus.
3. Between 1 and 2 the name of the stain goes before the pixels, where its place is known (E-cadherin, cPARP). Without a background or a ring
   the name decides, and else the nucleus. One press of the researcher goes before everything.

A comparison 3.0.0 is asked with `place`: `automatic` for this rule, `nucleus` or `cell` for what the researcher chose. The result holds the
decision with its ratio, the legend says where a stain was measured when that is not simply the nucleus, and Methods how it was found.
A request without `place` is measured in the nucleus and says nothing of it.

**Images measured before there were rings** (policies 1.1.0 and 1.3.0) have no place: the nucleus stands in, `found_from` is `not_measured`, and
the answer names the images (`without_rings`). A run with `measure_again` measures their adopted nuclei once more on the same outlines;
nothing is detected and nobody is asked. All earlier values stay the same to the last bit.

**Values.** A stain of the cell is measured as the mean over the nucleus and its ring together (`cell_mean`); without a ring, over
the nucleus. For stains that move between the two (p65, YAP, FOXO), the ratio of a nucleus is `log2((inside − background) / (ring − background))`,
and the value of an experiment the mean over its nuclei; a nucleus or ring that is not above the background has none. The metric
`log2_nucleus_over_ring` compares it on this scale, and the change is read as a ratio. The background is that of the image; one image
without any takes it from no other image but those of its experiment that were taken alike. Exposure, gain and the power of the
light multiply both sides of the ratio alike and withhold no P value; another pinhole or objective does.

**On what it was tried.** The rule and its numbers were chosen on these images, so they do not prove it. The images kept back
(`fixtures/public/stain-place/images.json`, part `last`) have been measured once for the ratio (below); for the place and the positive
cells not yet.

| | Ratio | Place |
|---|---|---|
| Human Protein Atlas: 10 nuclear proteins, one image each | 1.91 to 20.7 | nucleus, 10 of 10 |
| 20 proteins of membrane, cytoplasm and organelles; microtubules in the same 30 images | 0.25 to 1.68; 0.14 to 1.21 | cell, 50 of 50 |
| Zenodo 6643470, three nuclear stains; c-Fos (Zenodo 14228726) | 2.18, 2.63, 6.52; 2.75 | nucleus |
| E-cadherin, vimentin (Zenodo 7950222) | 1.14, 0.85 | cell |
| GLUT1, CD8 in tumours; Ebola virus and epithelial marker in organoids (Zenodo 17586960) | 1.07, 1.03; 0.97, 0.90 | cell |
| cPARP (Zenodo 11237850): dead round cells are bright all over | 1.13 | cell by the pixels, nucleus by its name |

In 54 of the 60 images with E-cadherin, one of the 9 of the organoids and all 8 of the tumours, nuclei and their surroundings leave less than 40% of the place
free, so that [the background](#how-brightness-is-decided-100-2026-12-25) can hold light of the cells. Without these images the first two studies have the same places (1.16, 0.75; 0.96); for the
tumours it could not be tried.

The nuclear proteins of the atlas end at 1.91 and the others at 1.68: the gap is narrow, and an image with few cells can fall on the wrong
side. The ratio of log2 follows the treatment: NF-κB −0.27 without TNF and 1.55 after 30 minutes; FKHR-EGFP −0.50, 0.41 and 2.02 in three
wells of BBBC013; a kinase reporter (S-BIAD478) 0.37 and 0.53 after 40 minutes at the two doses and −0.08 without.

**The ratio on images kept back** (2026-12-27, measured once, with the comparison as it is):

| | log2 of the ratio, mean of the experiments or fields |
|---|---|
| ERK reporter (S-BIAD478, 36 images, 4 fields of each well) after 0, 20 and 40 minutes: no inhibitor | −0.11, −0.11, −0.10 |
| 0.5 µM; 8 µM | −0.07, 0.21, 0.42; −0.09, 0.44, 0.53 |
| p65 (yardstick F03, 54 images, 3 experiments) after 0, 1 and 5 hours: wild type; without the gene | 0.21, 1.30, 0.27; 0.78, 2.84, 2.14 |
| ERK reporter of S-BIAD2275, 12 frames, against the authors' own ring of 4 px | inside / ring without background 1.09 to 1.18, theirs 1.32 to 1.60; correlation 0.89 |

The wells and the fields of S-BIAD478 are no independent experiments. The ring of 0.5 to 3 µm shows smaller ratios than that of the authors of
S-BIAD2275, in nearly the same order. The frames were read one by one without their pixel size, so a nucleus counted as 12 µm wide.

**Why not the ring alone.** It holds few pixels, and the noise of a dark place makes positive cells. In organoids where about 560 specks
had been outlined as nuclei, the ring alone called, with the limits of 2026-12-26, 27% of the cells without virus positive on the first day (nucleus and ring 6%; with virus 23%). The mean brightness of
whole images gave the wrong order in the E-cadherin study, and the stained area in the organoids; neither is offered in its place.
Of CD8 in tumours more cells lie above the start of the slider (up to 8%) than one sees in the picture (about 1% in the part looked at).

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

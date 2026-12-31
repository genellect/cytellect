# Generic region measurements — protocols 1.0.0 and 2.0.0

`cytellect_analysis.regions` supplies the typed measurement primitive for confirmed
2D fluorescence channels. The generic API and supervised worker add native
channel-TIFF input, imported/manual region masks, immutable edits and remeasurement,
source-linked descriptive figures, and private export/replay. This implementation
does not by itself establish an installed release or hosted analysis service;
delivery status is tracked in the README and roadmap. Existing NCL/GFP recipes,
scientific identifiers and measurement protocols are unchanged.

Development checkpoint (2026-10-04): protocol 2.0.0 adds explicit **area-only**
measurement in the area worktree. This increment is not yet merged, publicly
deployed or distributed in an accepted Windows package. The earlier PR #17
runtime-only candidates do not establish area acceptance. A combined `local.12`
package will be built after both increments are accepted on main, then checked
with all fifteen installed browser cases before publication.

## Inputs and biological identity

`RegionMeasurementSpec` records an analysis revision, field, region set/mask
revision, one to three channel identities, background ROI revisions, and optional
confirmed XY calibration. Each channel has an explicit ID and label, an optional
actual stain name, and required identity confirmation. Unknown chemical identity
remains unknown; actin or FITC need not become GFP/NCL to be measured.
`RegionMeasurementSpecV2` retains these identities and calibration but has no
background specification. Its required measurement policy is
`{"version":"1.0.0","mode":"area_only"}`; no raw-only or other new mode is supported.

The function `measure_regions(channels, labels, background_masks, specification)`
accepts grayscale arrays of any integer or floating-point type and any side, and same-size, original-coordinate
integer labels. Label zero is outside measured regions, not proof of biological
background; positive, possibly sparse
IDs identify regions. A disconnected union may deliberately share one ID and is
measured over all its pixels; it does not imply one biological cell. No detection,
cell boundary, nucleolus or channel meaning is inferred by this module.

RGB/extra axes, dimension/dtype mismatches, negative/noninteger/overflowing labels,
unknown channel IDs and duplicate metadata
are rejected in both protocols. Protocol 1.0.0 additionally rejects missing
or unconfirmed background ROIs. Its background masks must
be boolean, nonempty, confirmed separately for every channel and outside the
union of measured regions. Being outside a nucleus does not itself establish
biological background.

## Measurements and calibration

Both protocols emit one long-table row per nonzero region and acquired channel.
In protocol 1.0.0, it carries
region/channel/revision IDs, pixel area, raw mean/midpoint median/integral, and
the same values after subtracting that channel's background ROI median. The
shared existing `region_values` primitive computes intensities. Native negative
corrections remain signed; no clipping, epsilon or positive gate is introduced.
Integrated intensity is a pixel sum, not concentration.

Area in µm² is `pixel_count × pixel_size_x_um × pixel_size_y_um`. Both positive
finite sizes and an explicit confirmation are required. This supports anisotropic
pixels. Partial or unconfirmed calibration is rejected; absent calibration emits
missing µm² with `calibration_unknown`, never assumed square pixels. Empty label
sets emit `no_regions` and no measurement rows, rather than zero-valued objects.

Two intensity-limit diagnostics remain distinct:

- `storage_limit_fraction`: fraction of saturated pixels, which hold the largest value that
  the image can hold: the end of the dtype (255 or 65535), of the bits that the file records, or
  a limit that shows in the values. Unknown is null with `storage_limit_unknown`, never 0
  ([how it is decided](methods.md#saturated-pixels-saturation100)).
- `acquisition_saturation_fraction`: fraction equal to an explicitly confirmed
  acquisition maximum. A value without confirmation or confirmation without a
  value is rejected. Values beyond the dtype or below observed source samples
  are inconsistent and rejected. If neither is provided, this diagnostic is
  missing with `acquisition_limit_unknown`.

Where a person confirmed a limit, no other is looked for. These flags do not
change measurements or exclude regions automatically.

Protocol 2.0.0 counts the original mask pixels and computes calibrated area with
the same formula. No background ROI is needed, even when a region fills the
image. All six raw/corrected intensity values and both signal-limit fractions are
required nulls with `not_requested` reasons. They are not zeros, negative findings
or failed fluorescence measurements. Per-channel provenance records
`background={status:"not_measured",reason:"not_required_for_area"}` without a
fabricated background median, mask or confirmation.

The area path still validates unchanged source pixels and hashes, actual channel
identity, mask shape and acquisition metadata. A confirmed saturation limit below
an observed source value or above the dtype maximum remains invalid. Not
calculating saturation fractions does not establish unsaturated acquisition.
`area_px` and `area_um2` are the only available metric IDs; unknown calibration
remains `calibration_unknown`, while requesting intensity is rejected as
`region_metric_not_measured`.

## Traceability and scope

Table metadata stores the complete channel/region/calibration specifications,
source shape, original-pixel hashes, canonical mask hash, per-channel background
hashes/revisions, pixel counts and medians for protocol 1.0.0, or the explicit
not-measured background record for protocol 2.0.0. Hash format `cytellect-array-v1`
includes the array shape and canonical sample dtype plus little-endian samples;
these are pixel/mask hashes, not file-container hashes. API integration must
add the input file hashes and retain the same immutable revision boundary.

Hand-computed tests exercise signed correction, even-sample medians, unsigned
overflow, sparse IDs, anisotropic calibration, distinct intensity limits,
provenance and invalid inputs. The new table implementation is also compared
against all 615 saved actual ImageJ ROI references from the
[BBBC007 audit](../fixtures/public/bbbc007/README.md). This is reuse of an
independently executed ImageJ reference, not a new Fiji run or biological
segmentation validation. The two rejected RGB fields remain rejected. Background
selection in that audit is a numerical reference offset, not a certified
cell-free ROI.

## API, revisions and recovery

`region_contracts` is the JSON-native wire boundary. Channel/point collections are
lists in API/DB JSON and become tuples explicitly when constructing the strict
scientific specification. `RegionReport` response validation uses JSON mode for
nested strict scientific tables; it does not disable their validation. Unknown
condition, sample, date or experimental unit remains null. A name or field ID is
not evidence of an independent replicate.

`RegionReportType` dispatches the original report and separate `RegionReportV2`
by protocol version. The v2 report, every table and saved request must agree on
the area policy. Area requests require exactly `backgrounds={}`; supplied
backgrounds are rejected, not silently dropped. Absent/None policy keeps v1, and
`region_request_config` omits the new key in that case to preserve historical
JSON and fingerprints. The single strict policy type lives in dependency-free
`region_policy.py` so planning can share it without importing the analysis engine.

The initial generic upload accepts one to three channel TIFF files and an optional
original-coordinate integer label TIFF. This generic upload does not yet provide
multi-channel OME mapping; the existing recipe-specific OME path is unchanged.
Original filenames are not storage paths. Raw input and decoded-array files have
separate hashes and byte counts, checked by the worker. All storage stays inside
the owned private workspace.

Recipe 1.0 retains `manual` and `imported` sources and its original serialized
contract. Manual initialization creates an empty editable label plane. Recipe 1.1
adds `stardist_nuclear` with an explicitly confirmed nuclear-stain channel and the
fixed offline Fiji/StarDist fluorescent-nuclei model. The same Java bridge executes
on the actual selected plane; no GFP/NCL plane is fabricated. Nested
nucleus/nucleolus relationships retain their existing specialized recipes.

Nuclear probability, NMS and normalization percentiles are recorded. Native
coordinates and original measurement pixels are preserved. The standard-2g
detector plane stays within 2048 px per side and 2,700,000 total pixels. Inputs
above those bounds use nuclear-only detector
protocol 1.1.0: an explicitly recorded anti-aliased bilinear detector copy and
nearest-neighbour label restoration to original coordinates. Beyond 4096 px per side, and where small nuclei ask for an
enlarged copy, protocol 1.3.0 detects in overlapping tiles ([methods](methods.md#detection-in-tiles-nuclear-detector-protocol-130-2026-12-25)). Original measurement
arrays are never resized. Shapes, pixel-centre transforms and hashes are saved;
smaller planes retain the original detector path. Reduced-scale detection needs
mask review and is not guaranteed to preserve small nuclei. Reusing corrected labels does not rerun
Fiji. Per-field provenance distinguishes the original detector event from execution
in the current attempt, including source pixel/model hashes and correction history.

Generic edits reuse the pure label-plane operation extracted from the existing
mask implementation. The old wrapper still enforces nucleus/nucleolus containment
and dependent-child invalidation. Generic add, replace, delete, merge and split
operate on one logical region set without assigning parent/child biology.

Every edit or background/exclusion change creates an unreviewed analysis revision.
Unchanged masks preserve their mask revision ID; edited masks receive a new one.
Each field's provenance history keeps every edit across reuse, batches and cohorts;
descriptive outputs count these edits ([manual mask edits](descriptive.md#manual-mask-edits)).
An explicit `reuse_revision` can expand a representative-field trial into a batch:
previously analyzed selected fields retain their corrected masks, while newly
selected fields initialize from the chosen source. The recipe
and every reused field snapshot must be unchanged. Batch reuse must retain all
parent fields; omitted parent fields are rejected rather than silently dropped.
Canonical labels and their metadata are saved before background-dependent
measurement. Thus an edit that intersects a background ROI remains retrievable
after the visible measurement failure: correcting the background reuses the edited
pixels, not the original import. Previous revisions remain unchanged.

Changing measurement mode creates an unreviewed child while retaining compatible
corrected masks. The area child's empty background map is authoritative; opening
it must not restore a previous revision's background. Returning to intensity
measurement requires actual reviewed backgrounds. Planning answers do not supply
those confirmations; see [versioned adoption](analysis-planning.md).

Experimental metadata can be changed through `region-metadata`. This creates an
unreviewed child revision with explicit metadata changes, unchanged image identity
and reused masks. It does not mutate upload rows or prior scientific snapshots.
Subsequent trial-to-batch expansion retains the adopted parent metadata. The worker
independently verifies that an authorized metadata child changed no other source
properties; an altered image, recipe or unrelated source revision is rejected.

Partial failures and explicit reasons for excluding failed fields remain in the
report. Successful measurement rows are not erased by object exclusions; those
exclusions are separate statistical selection annotations. The shared supervisor
continues to own cancellation, recovery, lease fencing and final publication.
API ownership, active-parent CAS, review and retention apply to generic routes.

## Imports

An import takes whatever files a researcher chooses and makes fields of them (owner's decision, 2026-12-25;
[design](drafts/open-any-image/plan.md)). No file is judged before it is read, no type, colour, side or number has a
limit here, and nothing is asked. The room on the disk is the only end: 2 GiB stay free, as for every image
([I07](requirements.md#limits-that-stay-i07)), and what is registered stays. The workspace adds images in no other way
([what a researcher sees](web.md#research-workflow)). The routes above, one TIFF for each colour and one OME-TIFF, stay
as they are for the pages under `/legacy`.

| Call | What it does |
|---|---|
| `POST /v1/workspaces/{wid}/imports` | Announces the files: path, size and time of the last change, with an ID from the client and, if there is one, a plan that says which files are one field. Answers 202; the same ID with the same files is the same import |
| `PUT …/imports/{iid}/files/{number}?offset=` | The bytes of a file, up to 64 MiB in one request. After a break `GET …/imports/{iid}/files` says where to go on |
| `POST …/imports/{iid}/start` | Reads what has arrived whole. Starting again reads what is new, tries again what failed, and keeps what was read |
| `GET …/imports`, `GET …/imports/{iid}` | The state, the fields so far, what was set aside, and the files that gave no picture, each with the reason and what helps |
| `POST …/imports/{iid}/files` | Adds files, such as the folder that one of them needs. A file that gave no picture is taken once more when it is chosen again: it keeps its number, and 0 bytes of it have arrived |
| `POST …/imports/{iid}/files/known` | For each file that is chosen again, the numbers of those that have arrived already and hold the same, by their sizes and SHA-256 (of a file of more than 16 MiB, the SHA-256 of the SHA-256s of its blocks of 16 MiB), and not by their names |
| `DELETE …/imports/{iid}/files/{number}` | Takes one file out, also while it is read. The others keep their numbers. A file of which a field was made stays (409 `import_file_has_fields`) |
| `PUT …/imports/{iid}/arrangement` | Puts files together or apart (`plan`, and in `change` the fields that this is about), or uses pictures that were set aside (`use`). It says which `version` of the import the window has seen; when another window has changed it since, 409 `import_arrangement_changed` |
| `PUT /v1/workspaces/{wid}/reading` | Reads all fields of one form, or one field, in another way |
| `DELETE …/imports/{iid}` | Forgets an import that gave no field |

### What always holds

These rules hold in every step after the files were chosen. The code has one place for each of them, and
[`test_import_rules.py`](../tests/test_import_rules.py) plays random sequences of steps against them: two workspaces get the
same steps, and in one of them the computer gets in the way. Started again, both hold the same.

1. **An image never disappears by a reading.** It leaves the workspace only when, in the same step, others that show all of it
   take its place, or when the researcher takes it out. That step comes at the end, for all images at once: until then the old
   ones are there, and they stay when the reading is cancelled, stopped, or finds no room. Only images that are new are added
   while the others are still read. A picture that cannot be read in the way that was chosen is read in the usual one, and that
   is said, too; so every choice can be taken back.
2. **What is there stays as it is until the researcher asks for that image.** More files, another plan for names that are known,
   another name, or the same file in a second import change nothing about it. It changes when another way to read is chosen for
   it, when it is named to be put together or taken apart (`change`), when a picture that shows it is used, or when that use is
   taken back. One case more: a new image that holds all of its files and others besides takes its place, as when the DAPI files
   were chosen first and the whole folder after them; files that are added complete one image, and join no two. An image that
   stays is what it was made of, also when it is read in another way later and a plan says something else of its files by then.
   ([`import_images.py`](../packages/analysis/src/cytellect_analysis/import_images.py))
3. **Nothing is there twice.** A picture that is no image yet is set aside when an image of the workspace holds the same bytes,
   however that one came there (I12), or shows it. Among files that are read together a rule decides which one is used: the
   joined picture and not its tiles, the stack and not its projection. A picture that is added later and shows what is there
   already is set aside itself (`instead`); when the researcher uses it, those that it shows leave in the same step.
   When several images are arranged anew in one step, this holds in whatever order they are read.
   A copy stands for its image: what lies beside the copy belongs to that image, so a folder that is chosen again gives no
   image of its tiles. Between two imports, or two folders, names say nothing and only equal bytes tell what belongs together
   ("DMSO" of two days is two samples). So a picture that one import has set aside for an image is set aside in the others, too.
4. **What the researcher decided belongs to a picture** and moves only to the same picture. A picture is the files that hold
   it, and its number among the pictures of each of them: never another one of the same file. Where several become one, that
   one gets what was decided for all of them; where one becomes several, each of them gets it. What was decided for the tiles
   of a joined picture is taken over only when that one becomes an image for the first time. **An image that is wanted again is
   the same one**: with its ID, its group, its exclusion with the reason, its outlines, the roles of its colours, its links and its
   place in the settings. ([`replacement.py`](../services/api/src/cytellect_api/replacement.py))
5. **One broken thing costs that thing alone, and is named by its own name:** a file of a set, a picture of a file, an entry
   of a ZIP, a height of a stack, an image that is larger than what is free on the disk. The rest is read. Only what the bytes
   of a file say is called damaged. What another program or the disk holds back is tried a few times at once, and then at every
   start.
6. **A colour is called only what is recorded for it, and two recorded names that differ never share an ID.** Recorded
   wavelengths decide before the order. The order decides only between colours that no file names, and the reading of the
   image says so. A word that ends in a number is a name, and no detector: CD8, SMC3. A short name counts like a long one: ER
   beside its dye is another colour than AR.
7. **A picture is set aside for another one by its whole name and not by the beginning of it, and only when the other one
   holds what it holds.** "well 10" is no tile of "well 1".
8. **A colour picture loses nothing by itself.** It is one colour only when red, green and blue say the same at every pixel,
   the dark ones too; else it is three.
9. **What was asked for comes first.** A file that takes all time or memory is tried once more when all others are there, and
   after that only when the researcher starts the import again: no step that is about other images waits for it.
10. **Nothing in an import ends the worker or an analysis.** A step of an analysis that waits for an image that was replaced
    goes on with the one in its place, or says that there is none.
11. **The routes above stay as they are.** What an import doubts, such as the pixel size of exactly 1 µm that Bio-Formats
    gives for an image without one, when it reads the file and when it has written the OME record in it, is doubted in the
    import alone.

Three things keep their history, because the work of the researcher hangs on them: the IDs of the colours, the order of the
images, and what the pixels decided about [names that can be read in two ways](#names-that-can-be-read-in-two-ways).

### From files to fields

The files are kept as they were chosen, below the private folder of the workspace. Each gets its place there once, when it is
announced ([`import_files.py`](../packages/analysis/src/cytellect_analysis/import_files.py)): by its own names, so that the files of
a microscope find each other, as every system takes them, and 130 letters at most, the first folders shortened where there are too
many. Where a path comes again, as from the folder "DMSO" of two days, another tree begins for all that follows. A folder that
belongs to an image (`x.oif.files`) and is chosen by itself is placed beside that image, and so is a file that another one looks
for. Then ([`importing.py`](../packages/analysis/src/cytellect_analysis/importing.py)):

1. **Files that belong together are read together.** A ZIP is read like a folder, entry by entry. A file that names the
   others of its set (`.oif`, `.vsi`, `.nd`, `.HTD`, `Index.idx.xml`, `*.companion.ome` and others) is opened first, and what
   it uses is not opened again. Where two files name the same others, the first one has them, unless the other one names all
   of its files and more. A renamed copy of a file of a set has only its own planes: it is set aside as a copy. The folder
   that such a file needs may be chosen by itself, before or after it.

   In a plan the files are found by their paths when it comes: where several have one path, the first mention means the first of
   them, also when that one holds nothing or has not arrived. Then the image has one colour less and says so.

   Files that hold one colour, height or time each are joined by the plan, which the browser makes from their names; one of
   them that has another size in pixels is a field of its own, because it would have to be stretched. Where the names can be
   read in two ways, as the colours of one place or as several places (`WT_c1` and `WT_c2`, `sure: false` in the plan), the
   pixels decide ([below](#names-that-can-be-read-in-two-ways)). In a LIF, pictures of one colour each that were taken at the
   same place are one field.
2. **Every place that was imaged is one field.** A picture that only shows another one once more is set aside with a line
   that says so: the tiles of a joined picture, an overlay of single colours, a projection, a snapshot, a reduced copy, a
   copy with the same bytes. So are the label of a slide and the masks that programs write beside the images ([below](#masks-beside-the-images)). The researcher can
   use it all the same.
   A joined picture or a stack that is added after its tiles or its projection is set aside itself (`instead`), and says how
   many images it would take the place of. When the picture that is used for others cannot be an image, those are.
3. **The planes are chosen and the choice is recorded** ([methods](methods.md#planes-of-an-imported-field-field-reading100)):

| In the file | What is used | What can be chosen instead |
|---|---|---|
| Several planes along Z | The values are the sum of the planes; outlines are detected on the largest value of each pixel | One plane, or a range |
| Several times | The first one | Another one |
| Several colours | All. Light through the sample is marked as such | |
| Red, green and blue | Three colours. One, where the three say the same at every pixel ([how that is decided](methods.md#planes-of-an-imported-field-field-reading100)) | Three, or their largest value as one |
| Planes of which the file does not say what they are | Up to four are colours. Of more, the one in the middle, and none are put together | Colours, heights or times |
| One line, scanned again and again | A picture whose rows are the times | |
| A section that stands upright (XZ) | A picture whose rows are the heights. Nothing is summed | |
| Planes that are missing or damaged | The others. Those planes are named and never filled in | |

A field is saved as arrays (`channel-<id>.npy`, and `outline-<id>.npy` where outlines come from another plane) and as an
OME-TIFF of the same values (`ome.tif`), from which an export is replayed. Nothing after the import knows a format.

`image_info.reading` (`field-reading/1.0.0`, [`reading_contracts.py`](../packages/analysis/src/cytellect_analysis/reading_contracts.py))
records the source files with SHA-256 and size, the reader with its version, the position, the colours, the planes along Z
and in time, what the file does not say and what could not be read. A field that was registered in another way has no such
record, and its saved bytes are the same as before. `reading_lines` and `axis_note` of a listed field say the same in words
for the screen and for the axis of a figure; exports and the Methods say it in English
([`import_words.py`](../packages/analysis/src/cytellect_analysis/import_words.py)).

### Masks beside the images

Programs that outline cells save their result beside the image, as an image of its own (`a1.tif`, `a1_cp_masks.tif`). Such a file is not
a photograph: its brightness is the number of a region. It is set aside with a line that says so, becomes no field and no member of a group,
and one press takes it as an image all the same. Planes of whole numbers are looked at (`holds_regions` in `import_planes.py`), in which at
least 90% of the neighbours are equal, and then:

- **By its pixels alone,** whatever its name. There are at least two numbers, and no more than one for 16 pixels; half of them have 9 pixels
  or more; 99% of the pixels, and 99% of those of at least half the numbers, lie in the largest piece of their number; and where two areas
  touch, at least half of the borders are between numbers that do not follow each other. In a picture with few steps the steps follow
  each other.
- **As the mask of an image.** A mask of one value looks like the picture of a camera of one bit, or like one that was made black and white.
  It is a mask only when its name ends in mask or masks (`a1_mask`, `a1_cp_masks`, `a1Mask`), an image of the rest of that name and of the
  same size lies in the same folder, and it holds at most two values or areas that are solid. No other word counts, and none of a folder: a
  dim photograph in `ROI1` or `Cy3-labeled` has few values, too.

Several masks that their names put together as the colours of one field are set aside when every one of them is a mask. In doubt a file is
an image, which can be left out of the analysis like any other: that a photograph is set aside would be the worse error. So come in as images
most masks of one value as public collections name them, a mask for several files of one colour each, outlines with soft edges, labels
in colours or as fractions, and stacks of labels.

Tried on 2026-12-31 with files of 12 public collections. By their pixels 87 of 87 files with numbered regions are found, and none of 484 with
one value or a few; of these, 478 would be with such a name beside their image. Of 346 different public pictures, as they are, of few photons, dark, of one
bit and black and white, none is taken for a mask under any name; three of the pictures as they are would be if they were named and placed as one.

### Names that can be read in two ways

`WT_c1.tif` and `WT_c2.tif` are two stains of one field, or two coverslips. The plan says `sure: false` for such files, and the
import compares their pixels ([`same_place.py`](../packages/analysis/src/cytellect_analysis/same_place.py),
[how often that is right](validation.md#one-place-or-several)): two stains of one place agree in their pattern when the pictures
lie exactly on each other, and at no other shift. They have to agree clearly better than pictures of two names do, and than one
of them with the other turned round: pictures of single cells agree in the middle, whichever cells they show.

- It is decided once for all fields of the plan whose files differ by the same words, by up to 12 of them, spread over all.
  Compared is one plane of each colour, of a stack the one in the middle. A file that was compared is not opened a second time.
- **One place:** one field, as the plan says. **Several places:** the files of each word are a field of their own, with all
  their heights and times. A word that names a stain stays its colour (`GFP_1`, `RFP_1`); one that only counts (`c1`) counted
  the places and names no colour.
- **The pixels do not tell,** or nothing can be compared: the files stay apart, too. A field in two parts is seen at once, two
  samples in one field are not.
- The reading says that the pixels decided, or that they do not tell (`how`: `one_place`, `several_places` or `undecided`), on the
  screen and, for one place, in the Methods. A plan with `sure: true` decides otherwise.
- Files that come later are decided by all that is there then. What stands already stays as it is, until the researcher names it
  (`change`) with a plan that says `sure: true`.

### One stain, one channel ID

The same stain gets the same channel ID in every field of a workspace, whatever the order of the colours in its file and
also when images are added later ([`colour_identity.py`](../packages/analysis/src/cytellect_analysis/colour_identity.py)).
What decides, in this order:

1. The name and the dye that the file records; for files of one colour, the word in their names. A name is compared by whole
   words, so "NPM1-EGFP" and "GFP-NPM1" are one, and "NPM1-AF488" and "FBL-AF488" are two.
2. The shade in which a colour is shown ("Green"), when one of the two has no more than that, as a picture that was exported in
   the colours of the screen, and no wavelength says otherwise. The field says so. A picture on a bright ground (DAB, H&E, a photograph) shares its red, green and
   blue only with others of its kind, and never with a stain that shines.
3. The wavelengths. They tell two colours of one name apart, and match a colour without a name to one of the same light.
4. The number of the detector ("CH1"), between colours that have no name.
5. The order in the file, only between colours that nobody names, in fields of as many colours, two or more. The field says
   so. A colour that a file names is never matched by its place, and none without a name to one that has a name.

One colour alone has no order: without any record it shares its ID with the other single colours that have none, and the
field says so. The label of a colour is what its file says, or its number in the field ("c1"). A stain is only recorded
where a name says one: not "Green", and not "CH1".

### Reading in another way

`PUT /v1/workspaces/{wid}/reading` holds for every field of the same form (format, number of colours, Z, time), for those
that are added later too, or for one field alone. The new fields take the place of the old ones in one step when all are
read: at the same place in the list, with the condition and sample, an entered pixel size, an exclusion, the roles of the
colours, links and settings. Outlines and results do not move, because they belong to the pixels they were taken from. An
old field that a result was saved with is kept, and that result still opens; of one without a result only the record stays
(`replaced_fields`), and no copy of its pixels.

A brightness that the researcher typed in as a threshold stays while the values can be compared with it, as from one plane to
another one. The sum of planes and one plane cannot: then the threshold is found automatically again, and the settings say why
(`threshold_reset`, in words `threshold_note`) until another one is typed in.

A field that cannot be read in the way that was chosen, such as the height of a stack that its file lacks, stays as it is, or
is read in the usual way when it is new. The import names it (`without_picture`, with `kept`), and another choice, or none,
takes the note away. The way that was used before gives the same field again, with its ID and its outlines.

### What a broken file can do

The files are read by a process of its own, one import after the other and beside the analyses
([`imports.py`](../services/worker/src/cytellect_worker/imports.py)). Of the environment it gets only the names of a list:
what a program needs to start, and where the general reader lies. It has a limit of memory (4 GiB, or that of the worker when
it is lower) and of time without a sign of life (5 minutes). A file that ends the process, hangs or needs more is read once
more when all others are there, with most of the memory that the computer has free and 20 minutes. If that is not enough, the
answer names what the computer lacked and never says that the file is broken; it is tried again when the researcher starts the
import again, and makes way as soon as something else is asked for. It can be taken out while it is read. A name inside a file leads only to files of the same
import. Bio-Formats, for the formats that no Python library reads, runs once for all files, without network access and with
the same rule for names. The process ends with the worker, also while a library holds it. One waits ahead for the next import; when
it cannot start, it is tried again after a pause that grows to a minute, and an import that is started meanwhile gets a process at once.

What is broken is named by itself: an entry of a ZIP (`day 2.zip/a.tif`), a picture of a file (`day 1.ome.tif / Tile scan`),
a file of a set. The others are read. When files cannot be put together at all, each of them is named, and all other sets are
read. A field whose set lacks one file is made of the rest and says which colour or height it
lacks. Of a file that is missing only the name is kept, not where it lay on another computer.

A file without a picture is answered with a reason, its number in the import (`numbers`) and, where something helps, the next
step. `kept` says that an image of it is there all the same: from an earlier reading, or without the planes that could not be read
now:

| Reason (`why`) | When |
|---|---|
| `companions_missing`, `part_of_another` | The file needs others that were not chosen, or is a part of one |
| `cut_off`, `empty`, `damaged` | It ends too early, has no content, or no reader takes a plane out of it |
| `held` | Another program holds it, or the disk does not answer. Starting again tries once more |
| `memory`, `time`, `failed`, `reader_missing` | What the computer or the installation lacked. Starting again tries once more |
| `disk_full` | There is no room for this image. How much it needs and how much is free is said |
| `too_many_colours`, `too_large` | Only in an import that an earlier version read: it took four colours and 4,096 pixels a side. Starting again reads the image |
| `format_not_read_yet` | No reader knows it (3DHISTECH `.mrxs`, Zarr, HEIC, films) |
| `archive`, `password` | A 7z, RAR or tar file, or a ZIP with a password |
| `not_an_image`, `not_received` | A text or a document; a file that has not arrived whole |
| `too_much_at_once` | Only in the Web service: more was chosen than one container has room for. The other files are read |

### What was tried, and what is left

On 2026-12-25 all files of two public collections were imported, with the limits of the analysis taken off: 67 sets of the
microscope makers' own formats (89 files: CZI, LIF, ND2, OIB, OIF, OIR, LSM and two TIFF) and the 87 entries of the
[varied images](varied-images.md) (122 files). Every entry gave as many fields as places were taken: 132 and 469. Without a
picture stayed a file of 8 bytes, an ND2 that is cut off in its archive, a map without pixels, and a VSI without its folder;
with the folder it gave its field. Two images that hold the numbers of regions were set aside. Read a second time, all of them gave
the same, and nothing was made anew. The values are those of the reader, which is compared with a second one in
[`test_open_images.py`](../tests/test_open_images.py).

- The analysis takes every field that an import makes, whatever its type of values, colours and size
  ([limits that stay](methods.md#limits-that-stay-and-what-happens-at-them)).
- Of a film only one time point is measured.
- Stacks with another number of planes or another step are not pointed out when their sums are compared. The record of each
  field and the Methods name both.
- Not tried with real files, because neither collection has one: sets of plate readers (`Index.idx.xml`, `.HTD`, `.xdce`),
  MetaMorph `.nd`, `*.companion.ome` and the files of Keyence.

## Descriptive figures and reproducible exports

The first generic statistical adapter supports per-field descriptive output with
an explicit region/channel/metric selector. Area duplicated across channel rows
is checked for agreement and counted once per region. No p-value, inferential
confidence interval or independent replicate count is synthesized. A separate
[experimental-unit comparison](region-comparisons.md) explicitly records design,
acquisition comparability and the planned contrast family for generic markers.
It does not relabel another marker as GFP or enable the GFP regression implicitly.
Descriptive distributions by other groupings can be scientifically meaningful,
but are outside this initial per-field selector.

The private reproducibility bundle contains the long region CSV, field outcomes,
canonical NPY/TIFF masks, pixel-exact Fiji ROI exchange, background masks, settings,
Methods, source/environment identity and a file manifest. Background masks are
included only for protocol 1.0.0. CSV string cells are
protected against spreadsheet formula interpretation; negative numerical values
remain numerical. Raw TIFF files are included only with explicit opt-in.

Source-linked statistical figures require a reviewed revision. Before export,
the corresponding adapter recomputes the saved selector/design from the source table;
a changed plot value or source revision is rejected. Replay validates bundle and
raw-image hashes, remeasures saved masks through `measure_regions_versioned`, and regenerates
recorded SVG/PDF/PNG and source tables. It reports exact equality of
saved measurements, descriptions and experimental-unit comparisons when present.
Failed or unmeasured fields remain diagnostic
and are explicitly not reassessed by this measurement replay. No detector or model
download runs during replay.

V1 retains bundle `cytellect-region-reproducibility/1` and Methods 1.1.0. Area-only
uses bundle `/2` and Methods 1.2.0, retaining nulls and their reasons in the CSV
and report. Replay rejects a changed/missing policy, mixed protocols or added
background rasters, even if outer file hashes have been updated. It does not
retroactively convert old bundles or measurement tables.

## Validation scope

### Batch registration and retry identity

This is the route for one field of single-colour TIFFs. The pages under `/legacy` use it; the workspace does not.

The optional `client_upload_id` is a client-generated canonical UUID scoped to the
owned workspace. Repeating it with the same normalized input specification and
original file hashes returns the accepted field. Different bytes or metadata with
that ID produce `region_upload_id_conflict`; they never overwrite a field.
Uploaded filenames are not storage paths or identity. The transaction repeats
the identity lookup, checks quotas and inserts once, so concurrent retries cannot
double-count fields or bytes. Unused temporary files are removed.

Earlier versions of the workspace wrote a row of its selection under the same ID before sending the images,
with the file names, the state, the API's reason code when it refused them and, when one was chosen, the run
and group (`intake`). The workspace lists the rows without a field by the names of their files, and a
comparison that was saved with them counts them as missing images. They may be removed; a field's row may not.

An upload may carry an optional `display_name` (1–120 characters, no control
characters or surrounding spaces). It is saved with the field and its revision
snapshots as a label only: it is part of the retry identity, but never a path,
field identity or experimental metadata, and nothing is inferred from it. Uploads
without a name keep their historical fingerprint, and older fields have none.

The generic upload route retains authentication, ownership, expiry, Origin/CSRF,
body/time and concurrency limits before parsing. Its workspace count/byte quota
check occurs in the registration transaction, after the retry lookup. This lets a
previously accepted upload be recovered even at quota; a new over-quota request
may consume one bounded temporary upload before rejection and cleanup. Other
upload routes retain their previous pre-parse quota checks. Schema migration0002
adds nullable identity and planning columns without rewriting existing records.
Migration is forward-only: an older package whose migration history stops at0001
cannot reopen the upgraded database. Keep a compatible package for recovery;
do not erase the database or create an automatic research-data backup to force
a rollback. Download needed results before changing the installed application.

### Inspection before registration

`POST /v1/intake/inspect` judges one file for the routes that take one TIFF
([#284](https://github.com/genellect/cytellect/issues/284) W4). No screen asks it any more: the workspace
sends every file to an [import](#imports). It takes the file
and the route it would be registered by (`kind`: `native`, `display-rgb`
or `ome`), and belongs to no workspace. It reads the file with the same functions
as registration (`read_region_channel` for the channel slots of `/region-fields`,
`read_region_ome_channels` for `/region-fields/ome`), so both name the same reason
code for the same bytes; a test sends each sample to both. The answer gives:

- `role`: `image` when registration would accept the file as a one-file field;
  `label` for a 32-bit integer image, which registration refuses in a channel slot
  with `region_image_bit_depth_unsupported`; otherwise `unreadable`, also for an image of
  other numbers (32-bit float, signed 16-bit: `region_image_sample_type_unsupported`). An 8- or
  16-bit mask is an `image`: the role is never inferred from pixel content.
- `code`: registration's reason code for a label or unreadable file. A sound file of a kind
  that is not read has a code of its own, the same for a plain TIFF and an OME-TIFF: a stack in Z
  or time, pages whose meaning the file does not say, several images, channels without names,
  more than four channels, colour, a side above 4,096 px, or parts in other files.
- `found`: the file's own numbers that reason is about (`z` and `t`, `pages`, `images`,
  `channels`, `width` and `height`), else null.
- `shape` and `dtype` of the decoded image (the stored shape of a label image),
  the OME channel names in order (`null` where unnamed), the SHA-256 and size of
  the bytes sent, which registration records as the field's inputs.
- `thumbnail_png`: a base64 PNG of at most 256 px per side for display only. It
  takes every n-th pixel of the decoded plane (the first channel of an OME file)
  with the preview's default display, minimum to maximum and gain 1; a label image
  shows its labelled pixels in white when registration's label reader accepts it.
  The answer has no other display metadata and is not a measurement input.

For each code the pages under `/legacy` show a reason and one next step (`intake-reasons.ts`; its test reads the codes from the
API's source). A file that no reader opens can be saved as OME-TIFF in Fiji: Bio-Formats Importer, Image ▸ Duplicate… for one
plane, Bio-Formats Exporter as `.ome.tif`. It was tried on 2026-12-25 with Fiji `20260929-1417` (Bio-Formats 8.5.0) and the routes
for one TIFF:

| File, as the microscope or its owner saved it | Result |
|---|---|
| [OIB, Z 6, 2 channels](https://zenodo.org/records/7080902), [LIF, 4 channels](https://zenodo.org/records/7509202), [ND2, 2 channels](https://zenodo.org/records/15374754), [TIFF, 52 planes](https://www.ebi.ac.uk/biostudies/studies/S-BIAD1410), [TIFF, Z 16, 3 channels](https://gitlab.com/scikit-image/data) | Accepted as one field. Every pixel equals the plane that Bio-Formats reads from the original. Channel names are kept where the file has them |
| [CZI](https://www.ebi.ac.uk/biostudies/studies/S-BIAD3172), [LSM](https://zenodo.org/records/5731600), [OIR](https://zenodo.org/records/20758452), [VSI](https://zenodo.org/records/17590655), [IMS](https://zenodo.org/records/14675120) | Opened and saved. LSM, OIR, VSI and IMS accepted (the CZI was only saved); pixels not compared |
| [CZI whose channels record 8 and 16 bits](https://zenodo.org/records/15490555) | The exporter stops with an error. Split Channels and Save As ▸ Tiff… work, and both files are accepted |

It judges only what one file shows: readability, type and shape. Channel shape
agreement within a field, the four-channel limit and the workspace's field and
byte limits stay with registration. The route has the field upload's
authentication, Origin/CSRF, body and time limits before parsing, a concurrency limit
of its own (two inspections per API process, counted apart from registrations) and
its 256 MiB file limit. It saves no database row and no file: the bytes go
to a fresh folder under the private `tmp` directory under a fixed name, which is
removed before the answer, whatever the outcome. The file name is not read.

### Evidence boundaries

The 2026-10-04 area source checkpoint passed 150 focused tests across
`test_region_measurement_v2.py`, `test_region_area_contracts.py`, `test_regions.py`
and `test_region_contracts.py`, with no failures/skips. These check 6/12-pixel
regions and anisotropic .36/.72 µm² reference areas, strict null/provenance
contracts, invalid inputs and unchanged v1 serialization/signed calculations.
This is a focused core/contract run, not full CI or installed acceptance.
After integration, the coordinator separately completed 89 cases across the
existing descriptive/comparison/export suites and `test_region_area_exports.py`.
The latter contributes nine area cases covering source-linked descriptions,
closed-form Welch/paired arithmetic, mode rejection and original-pixel
export/replay with regenerated figures. These counts describe separate focused
runs, not a total full-suite claim. Independent
source review checked these adapter/export changes; reading code is not another
test execution. Private-image M4 and human-researcher M5 remain open.

Hand-calculated and adversarial tests cover strict JSON round trips, no-Fiji
manual/imported execution, signed arithmetic, source-file tampering, mask edits,
background-collision recovery, partial failures and exclusions, exact Fiji ROI
round trips, raw opt-in, export review/source gates and replay equality. Legacy
nuclear/nucleolar mask regressions are retained.

The BBBC007 public-image integration additionally exercised actual HTTP upload,
SQLite JSON snapshots, the supervised worker and HTTP measurement retrieval for
DNA plus actin. It produced 1,230 channel rows across six fixed mask sets; the 615
actin ROI measurements agree with the saved independent ImageJ references. The
DNA rows did not receive a new independent ImageJ comparison. Both previously
rejected RGB fields remained rejected at upload. This is arithmetic and input/API
integration evidence, not a new Fiji run, biological instance-mask validation,
verified camera-native radiometry or independent biological replication.

The nuclear-only adapter was also compared against the existing fixed detector:
two real-Fiji old/new command comparisons (default and nondefault parameters),
the five fixed BBBC039 fields and the two valid BBBC007 fields had identical nuclear
label pixels. The two preselected RGB rejections and previously reported low or
ambiguous detection scores remain in the evaluation record. Adapter equivalence
is not a new claim of biological accuracy or independent model evaluation. Original
NCL/GFP/legacy/ROI and recoverable-failure Fiji regression checks were retained.

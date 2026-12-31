# Validation layers

| Layer | Data | What it establishes |
|---|---|---|
| Numerical unit tests | Precisely defined synthetic pixels/masks | Equations, area/intensity arithmetic, invalid states, weighting, correction and replay |
| Image integration | Published real microscopy, source/axes/stains recorded | TIFF/engine/editor behavior on actual cells; detector comparison where annotation exists |
| [Varied real images](varied-images.md) (Japanese) | 87 public images of different targets, instruments, files and picture qualities | Whether researchers' images get through from the choice of the files to the figure, and what is lost or wrong on the way, failures included. Whether the detected outlines fit is not judged yet |
| [Whole experiments](flow-yardsticks.md) (Japanese) | 20 experiments with the names, folders, groups and repeats researchers have, made from public images | Whether a figure is reached, with how many operations, and which errors a figure shows without saying so |
| [Baseline of a release](#baseline-of-a-release) | Registered public images and what one release measured on them | A change to the code left outlines, measured values and statistics as they were |
| Public interface | Redistribution-cleared real images with attribution | Browser display, selection, layout and accurate explanation of supported channels |
| Private scientific validation | User-provided raw images outside repo/Cloud | Suitability for the actual experiment, manual/Fiji agreement and legacy reconciliation |
| Researcher PoC | Accepted local installation or approved private host, and participants | Completion, correction time, comprehensibility and reuse demand |

Public image availability does not make an RGB figure an unmodified quantitative raw input. Do not fabricate missing GFP/NCL channels or use a different stain as NCL. Label projections/crops and display conversions. Keep a fixed evaluation subset; record StarDist training-overlap uncertainty rather than claim held-out generalization.

Required software checks are in [contributing](../CONTRIBUTING.md). Browser evidence must include upload → detection → edit → explicit review → measurement → statistics → private export, plus mobile/desktop display and console errors. Public demo inspection is a separate check. A compiled UI is not proof of browser behavior.

Private acceptance remains open until raw images are supplied and evaluated. Provisional F1 goals (.90 nuclei/.80 nucleoli at IoU.5) are targets, not achieved performance. Final quantitative acceptance prioritizes agreement between reviewed masks/original pixels and reference calculations. Never force prior p-values or fixed cohort counts.

## Baseline of a release

`fixtures/public/baseline` keeps what one release measured on registered public images: the outlines, every measured
value with its background record, the per-nucleus summaries and the planned comparisons. `scripts/baseline.py` records
it and compares later results with it, on a developer's machine, in CI, on a server or on the owner's PC. It answers one
question: did a change to the code change a result? It shows neither that a detection is accurate nor that a conclusion
is true.

`manifest.json` names the release, the edition and its libraries, the machine, the recipes, and the SHA-256 of every
input image and file. Images, pixels, paths and generated identifiers are not kept.

| Set | Fields | What is run | CI |
|---|---|---|---|
| `actd` | 18, 640 × 640, 3 stains | nuclei, nucleoli defined by NPM1, nucleoplasm; raw and automatic background; the planned comparisons | yes |
| `cisplatin`, `oxaliplatin` | 18 each, 640 × 640, 3 stains | the same, automatic background only | no |
| `plk1` | 18, 1280 × 1080, 1 stain | nuclei; raw and automatic background; the planned comparison | yes |
| `large` | 6, 1536 × 1536, 2 stains | nuclei, nucleoli defined by NPM1 and by the dark places of the nuclear stain (`-dark`), nucleoplasm; raw values | no |
| `bbbc013`, `bbbc039`, `nuclear-scale` | 3, 5 and 1 | nuclei; raw values | yes |
| `cellpose` (not recorded yet) | 6 | the raw labels of Cellpose on a GPU, before the analysis binds and measures them: cells in the nuclear stain of `bbbc013`, nucleoli in the [NCL image](public-nucleolar-validation.md) and in the first and fourth field of `large` | no |

### Levels

| Level | What is compared | Limit |
|---|---|---|
| A | input images, outlines, region numbers, `area_px`, `touches_border`, reasons for missing values, exclusions, groups | identical |
| B | measured values and statistics | measured values 10⁻¹², statistics 10⁻⁹, relative to the larger of the two values. A `_corrected` value is judged against the value before subtraction when that is larger, a `log2_` value against 1: both can be close to 0, where a ratio says nothing |
| C | nuclei detected again on a CPU | per field the same number and a total area within 0.02 %; 99 % of all nuclei overlap their partner by 0.99 or more |
| D | nucleoli or cells detected again on a GPU, each kind by itself | changes of the number per field add up to at most 1 %; over all fields the shared pixels are 0.99 or more of the joined ones |
| E | the conclusion of a comparison of two groups | the difference moves by at most a tenth of the baseline's spread between runs; the direction in every run and, with a test, the side of 0.05 and whether the 95 % interval holds 0 stay the same |

Only A and B decide by default. The others are reported until the owner has approved their limits. A limit is not
changed after reading a result. Different processors change the last digits of a value, so results are compared at
level B between machines, not for equality.

### Compare

```sh
B="uv run python scripts/baseline.py"
uv run pytest tests/test_baseline.py                                      # what CI runs: from the saved nuclei, without Fiji
$B record --here --output <folder> --cache <folder> [--sets actd,plk1]    # detect again; needs CYTELLECT_FIJI_EXECUTABLE
$B compare fixtures/public/baseline <folder> --outlines cpu [--judge ABC]
$B conclusion fixtures/public/baseline actd/comparison <folder of saved CSV files>
python3 scripts/baseline.py csv <file or folder> <file or folder>         # private data, on the PC that holds it
```

- `--outlines` says how the outlines came about: `exact` when they were kept (level A), `cpu` when the nuclei were
  detected again (C), `gpu` when the nucleoli or cells were (D). Values are compared only where the outlines are the
  same, and the output says for how many fields. `--judge` names the levels that decide the exit code.
- The output lists what was recorded and what was not. A set that was recorded without some of its fields differs;
  with `--partial`, for fields left out on purpose, they are only counted. The exit code is 1 when a judged level
  differs, with the first 60 differences.
- `csv` needs only Python's standard library. It pairs the rows of two saved tables by their text columns, ignores
  generated identifiers, and prints counts and relative differences: no value, group, file or folder name, and a
  column that is not the product's by its position. Its output can be copied into a report as it is.

### Record a new baseline

The baseline is recorded again only when a change is meant to change results, with a new version of the calculation. The
pull request gives the reason and the output of `compare`. It is not recorded again to make a test pass.

1. Start the Docker edition of the newest release. For a change meant to change results, which no release has yet, use
   the commit of that change: the manifest then has no tag.

   ```sh
   git worktree add ../cytellect-released <tag or commit> && cd ../cytellect-released
   export CYTELLECT_RUNTIME_DIR=/unused CYTELLECT_CODE_REVISION=$(git rev-parse HEAD)   # the revision is kept in the manifest
   C="docker compose --project-name cytellect-baseline -f compose.yaml -f infra/compose.desktop.yaml"
   $C up -d --build --wait --wait-timeout 300 api worker && $C exec -T api cytellect invite --hours 24
   ```

2. From the working checkout, record twice on the same machine, one after the other, and compare: no value may differ.

   ```sh
   $B record --api http://127.0.0.1:8001 --origin http://127.0.0.1:3087 --invite <invitation> --output <first> --cache <folder>
   $B compare <first> <second> --outlines exact
   $B pack <first>        # puts it into fixtures/public/baseline and registers outlines.npz; it needs every set but cellpose
   ```

`cellpose` is a part of its own, with its own release, machine and date in the manifest: `scripts/cloud_measure.py gpu`
records it (paid; [runbook](drafts/cloud-migration/runbooks.md#18-クラウドの速さを測る)), and `pack` adds it to the other
sets or replaces it. Neither part changes when the other is recorded again.

An installed Windows edition is recorded with `--api http://127.0.0.1:<port> --local`.
The images of `large` are downloaded from Zenodo once; the others are in the repository.

### The baseline in the repository

| Item | Record |
|---|---|
| Release | `v0.1.0-local.65`, Docker edition, built from the tag without its Cellpose layer, which no set uses |
| Two recordings | 2026-12-24, the same machine, new containers for each. 87 fields, 219 outlines, 181,393 values and 9 comparisons: no value differed |
| Nuclei detected again | The source of the same day, run outside a container on the same machine: the same 6,239 nuclei, no value differed |
| Changed since | 2026-12-25: `area_um2` of the 429 nuclei of `bbbc039`, from the pixel size that its files record (0.645 µm) and that the release did not read. Every other value is the release's. `changed` in the manifest lists it |
| Measured again from the saved nuclei | The five CI sets: no value differed. With NumPy's newer processor instructions turned off, 15 of 114,564 values change, by at most 2.5 × 10⁻¹⁵, and no outline |
| Not recorded | An installed Windows edition; GPU detection (`cellpose`) |

## Detection in tiles

StarDist was run on the same detection copy (chosen by nuclear-size/1.2.0) once as a whole and once in tiles, on nuclear
planes of public images ([list](../fixtures/public/variety/catalog.json)): cultures (Z02, A02, I05, I06), a section of a
cleared mouse embryo (I17), and one field each of a CZI and a LIF file. 2026-12-25, real Fiji. "Same" is the same pixels.

| Image, copy (px) | One run | Tiles of 512 px: found, same, lowest IoU | Tiles of 1,152 px: found, same, lowest IoU |
|---|---|---|---|
| I17, 1617 × 1667 | 1,670 | 1,670, 1,660, 0.993 | 1,670, 1,664, 0.995 |
| Z02, 1539 × 1539 | 139 | 141, 130, 0.938 | 141, 134, 0.938 |
| CZI, 1471 × 1834 | 258 | 258, 258, 1.000 | 258, 257, 0.982 |
| LIF, 837 × 2048 | 1,814 | 1,814, 1,809, 0.938 | 1,814, 1,812, 0.978 |
| I05, 1st plane, 1473 × 1746 | 332 | 332, 317, 0.919 | 332, 317, 0.919 |
| I05, 3rd plane, 1440 × 1707 | 337 | 337, 336, 0.999 | 337, 336, 0.999 |
| I05, 4th plane, 1157 × 1372 | 461 | — | 459, 419, 0.557 |
| A02, 1307 × 1307 | 187 | 187, 183, 0.943 | one run is enough |
| I06, 1st plane, 1323 × 1323 | 142 | 142, 142, 1.000 | one run is enough |

- Tiles of 512 px (94 tiles, eight images): 4,879 nuclei in one run, 4,881 in tiles; 4,835 the same pixel for pixel, 4,858 with
  an IoU of 0.99 or more, all but the two additional ones 0.9 or more.
- Tiles of 1,152 px, as the product makes them: 5,011 and 5,011 nuclei on the seven images; 4,939 the same, 4,961 with
  an IoU of 0.99 or more, 4,998 with 0.9 or more. Three nuclei of the 4th plane of I05 have no counterpart above 0.5.
- The area of all nuclei together differs by at most 0.3 %. No nucleus was cut in two or counted twice.
- Pictures beyond 4,096 px have no result of one run to compare with: one run cannot hold them. Parts of the three large
  images with nuclei ([A16 to A18](varied-images.md#4096-画素を超える核を染めた画像2026-12-31)) were not compared either.

**A field of 10,000 × 10,000 px with four channels** went through the real worker and its supervisor, on a computer with four
cores that many other programs used at the time (load 20 to 30): a window of a mouse section of S-BIAD1184, 8 bits,
automatic background. 2026-12-25.

- With the scale of nuclear-size/1.2.0 (a copy of 8,022 px, 49 tiles): 60,407 nuclei in 32.5 minutes, 30 of them for the
  detection. At most 3.0 GB of memory, within the worker's limit of 4 GB: Fiji up to 2.5 GB during the detection, Python 3.0 GB
  while 241,628 rows were measured and written, after Fiji had ended.
- The measurement needs less memory since: 1.5 GB when the saved outlines were measured again, with the same values in every row.
- Not run to its end: the default, nuclear-size/1.3.0. Its nuclei are about 14.5 px wide, so that the copy becomes 13,755 px and
  144 tiles; 80 to 100 minutes are estimated on the same busy computer.
- For the screen (one request each, on the same computer): the picture 7.7 s, then 0.0 s from its cache; the outlines 95 s; the
  table 27 s, 145 MB. The outlines are made faster since: 0.6 instead of 5.4 s of processor time on a part of this field with
  5,761 nuclei. The whole field was not timed again.

**Images of 8 and 16 bits are measured and exported as before.** For nine registered fields (three of 8 bits, six of 16) the worker
made 117 analyses from the saved nuclei, with the code before this change and with that of f3f88fa90: the four measurement
protocols, an edit, four nucleolar detectors and the nucleoplasm of each, and the export and replay of all. All 2,205 files were
the same byte for byte, previews and outlines included (of the ROI archives, which hold the time of writing, every entry). After
the import had been joined, the same comparison of 47f07f8a6 with the import alone (282db7927) gave no difference, either.

Nuclei were also detected again with Fiji in 45 fields of the [baseline](#baseline-of-a-release) (`bbbc013`, `bbbc039`,
`nuclear-scale`, `actd`, `plk1`) under nuclear-size/1.3.0. Against a recording of 1.2.0 of the same day and machine, all 81 outline
images and every measured value were the same, but for the areas of `bbbc039` in µm², which that recording does not have (their
pixel size is read from the files since). Against the published baseline (1.1.0), 79 of 81 were; the other two are the fields
that 1.2.0 had changed. Not recorded: `cisplatin`, `oxaliplatin`, `large`. This was
before the rules of 1.2.0 took their final form (2026-12-26), and was not repeated after it; the comparison of 1.2.0 with 1.3.0 on
[other images](public-nuclear-size-validation.md#130小さな核と1-回の検出に入らない視野) was.

**Images of other kinds, from the choice of their files to the replay.** The files were chosen, sent and read by the import, one
field was detected with real Fiji under nuclear-size/1.3.0, measured with the automatic background, measured again from its
outlines, exported and replayed. 2026-12-25.

| Image | Values measured | Regions |
|---|---|---|
| S-BIAD1495, 24 files with two colours and 5 planes along Z; the first field, 384 × 512 px | sums, `uint32`; outlines from the largest values, `uint16` | 21 |
| R01, one RGB picture, 520 × 696 px | three colours, `uint8` | 88 |
| B06, five files, one for each colour, 520 × 696 px | five colours, `uint16` | 74 |
| Z10, three colours and 28 planes after deconvolution, 172 × 157 px | sums, `float32` | 3 |
| I15, super-resolution (SIM), three colours, 256 × 256 px | `float32` | 43 |
| X2, a mosaic exported as RGB, 4,742 × 4,749 px, detected in 25 tiles | one colour, `uint8` | 17,253 |

No field failed, every integrated value was the sum of the measured plane inside the outline, the second measurement gave the same
means, and every replay matched. This shows that such images go all the way. It does not show that the outlines are right: Z10
and I15 have no nuclear stain, and that of X2 is not recorded. The import read the names of the five files of B06 with
a plan, as the screen sends it.

**An experiment from its files to the figure.** 60 CZI files were chosen, sent and read by the import, all nuclei were detected
with real Fiji (nuclear recipe 1.9.0), measured with raw intensity 1.3.0 and compared by 3.0.0, by the route of the screen and by
the statistics job; both gave the same numbers. The exported ZIP, calculated again from its images, gave the same measurements and
the same results, with every nucleus judged anew. 2026-12-25. The files hold pieces of 512 × 512 px of S-BIAD1013 (MCF7 cells, EdU
and Hoechst): three plates stand for three experiments, and four of its treatments for four groups. In the second experiment the
EdU values were doubled and cut at 65,535, and the file says twice the exposure. 9,017 nuclei.

| Group (treatment in the study) | EdU-positive, % | The authors, % | Mean EdU, thousands | The authors, thousands |
|---|---|---|---|---|
| DMSO (PBS) | 83, 86, 85 | 73, 73, 72 | 14.8, 13.3, 13.6 | 14.5, 13.9, 14.6 |
| 0.1uM (TGF-β2) | 80, 84, 82 | 65, 68, 66 | 15.1, 14.2, 14.6 | 14.0, 14.1, 13.5 |
| 1uM (TGF-β1) | 75, 74, 75 | 58, 59, 59 | 12.7, 11.3, 12.7 | 12.1, 12.0, 11.8 |
| 10uM (CDK4/6 inhibitor) | 2.3, 2.2, 4.3 | 3.6, 2.7, 3.4 | 0.30, 0.25, 0.53 | 0.45, 0.30, 0.38 |

The authors' numbers are those of the whole wells (`Primary_analysis.xlsx` of the study), here of the two wells that a group was
cut from.

- **Exposure.** Taken as recorded, the second experiment lies at twice the others (28.5, 26.6 and 22.7 thousand); divided back, as
  the comparison does, at 14.2, 13.3 and 11.3. The changes within the experiments are ratios, so the P values are the same either way.
  These files were put together for this test and do not say what the microscope was. Since 2026-12-29 the exposure is divided by only where a file
  says that it was no scanner, as the 27 colours with an exposure in the published CZI files that were read do: for these files the second experiment now stays at twice
  the others, with a line that names it. Each experiment has its own limit, so no nucleus is called otherwise (limits 1,142, 2,108, 1,085).
- **The test** (calculated again 2026-12-27; all 9,017 nuclei, their values and which are positive are identical to the first run).
  The first version of 3.0.0 tested every group with one spread from all four and gave 0.006 for the 12% less at 1uM. The present
  one compares two groups by their own changes:

| Mean EdU against DMSO, n = 3 experiments that hold all groups | Change (95% CI) | P (Holm), first version | P (Holm), now |
|---|---|---|---|
| 0.1uM | +5.4% (−2.3 to +14) | 0.079 | 0.098 |
| 1uM | −12% (−22 to −0.9) | 0.006 | 0.087 |
| 10uM | −98% (−99 to −93) | < 0.001 | 0.012 |
| Test | | analysis of variance with blocks, plain values, one spread, 6 degrees of freedom | paired t tests on the logarithms, a spread each, 2 degrees of freedom |

  Both tests fit a design in which every experiment holds all groups. The first one is right only if all groups spread alike, which
  three experiments cannot show; as ratios the changes at 10uM spread 8 to 13 times as much as the others. In 40,000 simulated studies with
  the spreads of this experiment, a difference of 1uM that is not there is found in 2.3% (first version) and 2.8% (now); where 1uM
  spreads three times as much, in 7.0% and 2.8%. The price is power: a true −12% is found with three experiments in 82%
  and 45% of the studies, with four in 97% and 81%, with five in more than 99% and 96%.
- **Positive nuclei.** The three limits are 1,142, 1,054 and 1,085, also with the rule as it was changed on 2026-12-27 (no nucleus of the 9,017 is called otherwise). Twice or half as much moves no share by more than 3 points.
  In the first three groups the shares are 10 to 17 points above those of the authors, whose table compares a nucleus with a
  ring around it. Of 113 nuclei drawn at random from these groups, Claude, an AI and no expert, saw 77.0% positive, without their
  value, group or experiment; the limits call 78.8% of the same nuclei positive. The two that differ are dark nuclei in the light
  of bright neighbours.
- **Background.** It is 0 to 4 in the EdU images of this study, so it changes nothing here. In 18 images of Zenodo 6643470 (5-EU
  with and without actinomycin D, three experiments, 159 nuclei) it is 715 to 1,327, about 40% of what is measured in a nucleus:
  the change is -4.6% as recorded and -8.7% above the background (ratios of geometric means). Neither is a difference (P = 0.67 and 0.57).
- **Settings.** 27 ND2 files of Zenodo 7950222 (Nikon A1, three groups, three experiments; only their records were read): in two
  of the three experiments the groups were taken with other detector voltages (40 to 58), laser powers (2 or 3%) and pinholes (20
  to 59 µm). The decision about the brightness lists all three as settings that differ, and divides by no exposure. As the general
  reader gives them, these files all have a gain of 0 and an exposure of 1 to 3 s.
- **Time.** While only the limit moves, an answer took 0.15 to 0.2 s, once 0.32 s; the first one, with 60 results to read, 2.9 to
  4.4 s, about 1 s of it on the processor. The computer was busy with other work.

Small nuclei in enlarged copies: [size of the nuclei to detect](public-nuclear-size-validation.md#130小さな核と1-回の検出に入らない視野)
(Japanese). Not checked with the model itself: Cellpose in tiles. The runner's own normalization was checked to use the levels
of the whole field in every tile, and the joining of tiles with a stand-in for the model.

## Recorded external and independent checks

- [BBBC039](public-validation.md): fixed published nuclear test subset; retain field-level errors and training-overlap limitations.
- [Published NCL image](public-nucleolar-validation.md): real 16-bit image and explicit channel metadata discrepancy; no nucleolar ground-truth accuracy claim.
- [Size of the nuclei to detect](public-nuclear-size-validation.md) (Japanese): nuclear-size/1.2.0 on images of sources it was not developed on (cultures at 10x to 63x, sections of more than 20 mouse tissues, embryos, large scans, nuclei that fill much of the field, fields without nuclei), with the split fixed before any result, results by kind and the failures that remain; nuclear-size/1.3.0 on those of these images whose nuclei had been too small for a copy that is never enlarged.
- [Nucleolar shape and signal metrics](public-nucleolar-shape-validation.md) (Japanese): Schmidt et al. DS6b and DS1 with a tuning/evaluation split and rules fixed before reading values; resolution error, measurable rates and missingness per condition; no hand-drawn ground truth.
- [BBBC013 GFP](public-gfp-validation.md): 817 ImageJ/Python object comparisons on published 8-bit exports; native FRM intensities remain unvalidated.
- [Statistical audit](archive/scientific-audit-2026-10-02.md): closed-form t references, explicit CRV1 matrix calculation, selection/missingness/pairing checks.
- [Figures](figures.md): physical/vector/font/source checks.
- [Browser evidence](web.md), [Fiji installation evidence](fiji.md), and [release path](deployment.md).

## Which colour shows the nuclei

Where no name says it, an import asks the pixels ([`nuclear_colour.py`](../packages/analysis/src/cytellect_analysis/nuclear_colour.py)):
nuclei are compact parts that lie apart, in no other colour as convex, or in no other as even. In doubt the first colour in the
same order is taken as the likely one (below). The answer decides where the detector looks first. The outlines are seen before they are used.

Tried on 2026-12-27 with public images. The rule was made on the first two rows and then not changed any more:

| Images | Right | Wrong | Not told |
|---|---|---|---|
| 39 fields whose files name DAPI, Hoechst or DRAQ (files of the makers, varied images) | 13 | 0 | 26 |
| 69 fields without such a name, judged by eye where a colour was given | 10 | 0 | 59 |
| 19 fields of ActD and BBBC007 (only the rule on evenness was made on them) | 15 | 0 | 4 |
| Not seen before: 60 fields of a plate with DAPI and Cy5 | 29 | **1** | 30 |
| Not seen before: 19 fields in five and two colours, judged by eye where a colour was given | 3 | 0 | 16 |

The wrong one is a field with three cells at its edge. The images of one choice with the same colours are therefore asked together,
and most of those that say anything decide: so asked, the plate gives DAPI. Not told are mostly sections full of nuclei, single
cells, and colours that both show nuclei.

The likely colour, on 2026-12-29, each image asked alone and without its names: right in 22 of 28 varied public images whose nuclear
colour is known by name or by eye, and in 49 of the 60 fields of the plate (all together, as they are asked, give DAPI). Three of the
six wrong ones have a DAPI name, which comes first; the others are two views of one large cell and an image out of focus. Four other
orders of the same two properties were no better (21 to 23, 47 to 54); none was fitted. It is a first guess to be corrected with
「核の色」, and no result.

Tested on 2026-12-30 and not taken in: that nuclei are drawn blue in a colour picture (RGB), so that its likely colour is blue where the
pixels are in doubt. A limit (blue with at least a quarter of the contrast of the strongest colour) was added after the first count, which
took the trace that a JPEG leaves in an empty blue for nuclei. Right without and with that rule:

| Images | Without | With |
|---|---|---|
| All 6 colour pictures of the varied public images that show nuclei and name no stain | 4 | 6 |
| 63 fields of two plates, drawn as TIFF: nuclei blue | 53 | 62 |
| the same, nuclei red or green, blue empty | 53 | 53 |
| the same, nuclei red, blue the other stain | 53 | **31** |
| the same as JPEG (quality 60): nuclei blue | 50 | 62 |
| the same as JPEG, nuclei red or green, blue empty | 50, 52 | **46, 47** |
| the same as JPEG, nuclei red, blue the other stain | 51 | **30** |

The two pictures that it adds are two views of one specimen, and it is wrong far more often where nuclei are drawn in another colour. The
guess stays that of the pixels. All colours are shown until its outlines are used, so that a wrong one can be seen.

## One place or several

Names such as `WT_c1` and `WT_c2` can mean two stains of one field or two coverslips. The import asks the pixels
([`same_place.py`](../packages/analysis/src/cytellect_analysis/same_place.py), same-place/1.0.0): two stains of one place agree in their
pattern when the pictures lie exactly on each other, and at no other shift. Pictures with one thing in the middle, such as single
cells, always agree best there. So those of one name also have to agree 1.5 times as well as pictures that cannot show the same
place: those of two names, and a picture with the other one turned round. A single pair of pictures needs a larger agreement (6.5)
than the mean of several (5.0 for six pairs). An agreement below 4 is what chance gives: several places. Between the two the pixels do
not tell; the files then stay separate images, and the reading says why.

Tried on 2026-12-26 with public images: the whole fields of 18 of the twenty experiments on which the flow of the workspace is measured
(cultures, sections of several organs, a plate; F13 and F20 were left out because their files were not at hand as single planes, and one
stain of F06 because one picture stands for all of its fields), and pictures of 34 to 396 px around single nuclei of 15 of them. For every
case 1, 2, 3 or 6 names with 2 to 4 pictures each were drawn at random: either the colours of one place, or as many places in one stain.

| | Names | Taken for one place | Several places | The pixels do not tell |
|---|---|---|---|---|
| Colours of one field | one | **73 of 83** | 4 | 6 |
| | two to six | **233 of 242** | 2 | 7 |
| Several fields in one stain | one | **0 of 90** | 81 | 9 |
| | two to six | **0 of 227** | 215 | 12 |
| Colours of one cell | one | **18 of 78** | 29 | 31 |
| | two to six | **63 of 230** | 54 | 113 |
| Several cells in one stain | one | **0 of 80** | 37 | 43 |
| | two to six | **0 of 224** | 126 | 98 |

The limits were chosen on the experiments with an odd number. On the others alone, which were also looked at on the way, 31 of 38 and 102 of
107 colours of one field are recognized, and none of 45 and 119 several fields is taken for one. Stains that have little to do with each
other are the hardest (DAPI with Iba1 in F05, with GFAP or Iba1 in F16, with F-actin in F19). Most pictures of single cells are too small
to tell. What is not recognized as one place becomes separate images, which the researcher sees and can put together.

With the files of the microscope makers and the [varied images](varied-images.md), one name each:

- The fluorescence colours of 94 of 114 pictures are recognized as those of one place; 7 are called several places, for 13 the pixels do not
  tell.
- 23 pictures show one thing in the middle or nearly so: a nucleus, an egg, an embryo, a round section. The colours of 19 of 21 are recognized.
  Two different things under one name are taken for one place in 4 of 251 pairs, and in none of 115 draws with three or six names.
- Of a stack the import compares the plane in the middle, so that not all planes are read for it, and that has a price. Tried with the 16
  stacks of two or more stains that have at least three planes:

| | Middle plane | Largest value of all planes |
|---|---|---|
| Colours of one stack, recognized as one place | 11 of 16 | 13 of 16 |
| One stain of a stack with another stain of another stack, kept apart | 55 of 56 | 56 of 56 |

The pair that only the middle plane takes for one place is the first stain of G01 (`cells3d.tif`) with the second one of I11 (3D-SIM).

## Completion audit regression coverage

The post-local.6 audit follows the researcher workflow against requirements, including combinations
that individual module tests did not exercise. A source fix is not evidence that an already
downloaded release contains it; see the exact release source in [local delivery](archive/local-release-0.1.0.md).

- Incomplete OME plane mappings are rejected before tifffile can create zero-filled missing channels.
  Valid explicitly reordered channels and self-referencing UUID metadata remain covered.
- Headers that describe no image are refused before tifffile reads pixels: pages that lead back, more than 10,000 pages
  with those nested in them, more than 16 MiB of values loaded with the pages, colour samples stored neither together nor
  in planes, and tiles smaller than the format allows or larger than the largest image (`open_tiff` and `read_pixels` in
  `images.py`). A damaged tag that tifffile leaves out does not count, and ImageJ's metadata may be as long as the file.
- Re-segmenting only some fields cannot adopt new global detection parameters. Background ROI and
  exclusion changes travel atomically with the new immutable revision.
- Measurement tests cover nucleoplasmic area, distinct candidate states and a manual GFP upper
  bound's exploratory provenance. A recoverable nucleolar operation failure retains nucleus
  measurements and missing compartment values; it requires correction or reasoned exclusion.
- `test_export.py` recalculates a six-field comparison and its source-linked figure from original
  pixels and saved masks. Explicitly excluded failed fields remain excluded during replay.
  Native definition sensitivities carry alternate reviewed masks for independent recalculation.
- `test_numeric_export.py` verifies original CSV hashes, normalized observations, saved statistical
  conditions, Methods and replay figures, plus ownership and deletion for the downloadable package.
- Independent statistical reference tests cover the repeat-length coefficient with an explicit
  matrix/sandwich calculation, in addition to Welch, paired and group-model comparisons.

These are software regression checks. They do not establish that a selected biological unit is
independent, that an exploratory adjustment estimates a causal effect, or that the detector fits
the user's private experiment.

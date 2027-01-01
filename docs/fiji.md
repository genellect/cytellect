# Fixed Fiji image engine

Cytellect executes the actual Fiji StarDist 2D implementation and its embedded
**Versatile (fluorescent nuclei)** model. There is no silent watershed, Python
StarDist, given outline, or connected-component replacement for nuclear detection.
A missing/mismatched engine fails the field explicitly.

For original CZI files, use the separate [offline Bio-Formats conversion procedure](converting-czi.md). The Web reader does not silently convert unsupported axes or display RGB into native quantitative input.

## Install once, at setup/build time

Requirements: x86-64 Linux or Windows, Python 3.12, outbound HTTPS during setup,
and enough disk space for the Fiji/JDK archive plus extraction. The destination
must be outside the repository and must not already exist.

```bash
python scripts/fiji_setup.py /opt/fiji --platform linux-x64
export CYTELLECT_FIJI_EXECUTABLE=/opt/fiji
uv run pytest -m fiji -q
```

On Windows choose an absolute directory outside the checkout, use
`--platform windows-x64`, and set the environment variable to that directory.
An existing Fiji launcher path is also accepted; its parent must contain the
locked jars/plugins and bundled JDK. User installations are never modified.

The installer downloads the dated official Fiji archive **20260929-1417**, verifies
its published SHA-256, then verifies each additional plugin and the embedded model.
It records the installed jar/JDK inventory in `cytellect-runtime.json`. The
authoritative URLs, hashes, model member and licenses are in
[the runtime lock](../engines/fiji/runtime.lock.json). Runtime workers never invoke
the installer, Fiji updater, model URL input or an external download.

Rate limits, gateway errors and dropped connections are retried with backoff; any
other HTTP status stops setup. When the retries run out, the error names the last
failure (for example `HTTP 429`) and the URL. `--cache-dir <dir>` keeps each verified
download under its SHA-256 and reuses it on the next setup after checking the hash
again; a copy with another digest, or one that cannot be read, is downloaded anew.
CI keeps this directory between runs once a setup has succeeded (see
[CI](ci.md#外部からの取得)).

## CPU/headless compatibility and privacy

The fixed Java bridge calls Fiji's ImageJ services directly. It uses Java 21,
`java.awt.headless=true`, explicit legacy preinitialization and
`--add-opens=java.base/java.lang=ALL-UNNAMED`. It needs no display/Xvfb for the
tested operations. CPU TensorFlow 1.15 comes from its pinned JNI jar; CUDA is
disabled. The source bridge is compiled from repository-controlled Java files: a
worker compiles it once per installed version into `engine-cache/` in the private
data directory (named after the runtime lock, the bridge sources and the Java
executable, moved into place only when complete); without a worker cache it is
compiled in the attempt directory, as before. The Store package ships it compiled.
Submitted macros/code/URLs are not accepted.

**Bridge session (#317 A1).** A worker's analysis session keeps one JVM for its
successive bridge requests: `CytellectEngine --session` reads one request.json path
per line and answers `ok` or `error`, with one ImageJ context, so the context and
the StarDist model are set up once instead of for every field. The requests,
parameters, model and outputs are those of a one-shot run. A failed request, a
timeout or a change of runtime ends the JVM; it also ends after 100 requests or five
minutes unused. Its model and Java scratch is one owned temporary directory under
`runs/`, released when the JVM ends and reaped after a crash like any other.
Equality with one-shot runs is a real-Fiji test on registered public images
(`test_real_bridge_session_matches_one_shot_runs_on_public_images`). Installation
checks (`install_check`) keep one-shot runs.

**Prepared engine (`engine-start`, [in use since 2027-01-01](methods.md#faster-ways-to-calculate-the-same-2027-01-01)).**
Without it (`CYTELLECT_FAST_PATHS=,`), every start of the JVM reads the 141 MB JAR of TensorFlow to
check its hash, unpacks 189 MB of libraries from it into the scratch, and opens the 658
JARs of the distribution. With it, a start uses a directory that holds the compiled bridge
(`classes/`), TensorFlow's library (`natives/`; 189 MB on Linux, 79 MB on Windows) and
their SHA-256 (`prepared.json`). The labels and records are the same on both ways
(`test_a_prepared_engine_gives_the_same_labels_and_records`).

| Place, the first that exists | Made | When a file is not as recorded |
|---|---|---|
| `<Fiji>/cytellect-prepared/engine-<id>/` | by `scripts/prepare_engine.py` while an image is built (`infra/Dockerfile.python`) | the engine stops: `fiji_artifact_hash_mismatch` |
| `engine-cache/engine-<id>/` in the private data directory | by a worker at its first start, under another name until it is complete | the worker ends its own JVM and makes the engine again, once |

`<id>` is made as that of the compiled bridge above. All files are checked before every
start of a JVM. The pinned hash of TensorFlow's JAR is checked whenever the JAR is read or
on the class path; the other pinned files are checked as before. A worker adds nothing to
the Fiji directory, whose files the Windows setup compares. Each start renews the time of
the engine's directory in the cache, and an engine of another version leaves the cache
after a day without a start. The Store package, which ships these parts in its own way,
starts as before, and so does the installation check, which has no cache.

A prepared engine in the cache never stops a detection. A rename that is refused because a
program holds a file open (on Windows a virus scanner, or the JVM of another worker) is
tried for ten seconds. When the engine cannot be made, put in place or replaced, the JVM
starts the way it does without the switch, from a bridge compiled into the output of that
detection, and the engine records of its results have `"prepared_engine": "not-used"`.
The next JVM tries again.

With a prepared engine, the class path is the 120 JARs (131 MB) in
[classpath.lock.json](../engines/fiji/classpath.lock.json): those that Java loaded classes
from while it ran the four kinds of detection (nuclei, positive regions, nucleoli defined
by NCL, the legacy recipe). Without a prepared engine, or when one of these JARs is
missing, the whole distribution is used and the engine record of the result has
`"class_path": "whole-distribution"`. After a change of the runtime lock, make the list
again:

```bash
uv run python scripts/prepare_engine.py --list-jars
```

**Compatibility pin:** StarDist 0.3.0 / CSBDeep 0.6.0 use TensorFlow 1.15 generated
protobuf classes. Fiji's protobuf 4.28.2 caused `NoSuchMethodError` during real
model loading. The adapter explicitly puts the pinned **protobuf-java 3.25.8**
ahead of the distribution classpath. Removing this pin requires a real model
inference regression test.

ImageJ preferences are process-local memory. Temporary images, extracted models,
Java temp files and masks stay inside the private attempt directory. Model/native
scratch uses a short random child of the owning attempt, separate from the longer
per-field output path. It is removed after Java exits, including on exceptions;
forced termination leaves any residue within existing attempt-retention cleanup.
This layout is required because TensorFlow 1.15 on Windows failed to open model
variables at a 264-character path even though a shorter installer smoke passed.
The adapter rejects a configured scratch root whose longest known model path
would exceed a conservative 240 characters with `fiji_temporary_path_too_long`.
It never moves research images into a shared operating-system temp directory.
The installer now checks a deliberately long canonical field path as well.
The adapter
suppresses third-party stdout/stderr because those streams include paths. Only
fixed error codes are exposed. The worker must enforce process-tree cancellation,
memory limits, retention cleanup, and network isolation. Java heap is bounded at
2 GiB; the surrounding worker/container limit must also account for native TF memory.

## Automatic detection capacity

The provisional **standard-2g** profile bounds the plane submitted to one run of StarDist to
**each edge at most 2048 pixels and total area at most 2,700,000 pixels**.
Since 2026-12-25 no image is rejected for its size. What one run cannot hold is detected in overlapping
tiles of at most 1,408 px (protocol **1.3.0**,
[methods](methods.md#detection-in-tiles-nuclear-detector-protocol-130-2026-12-25)): fields beyond 4,096 px a side, copies
that are enlarged for small nuclei, and the native NCL/GFP adapter beyond the bounds above, which detects the nuclei
in tiles first and gives them back to the same operation for the nucleoli.
For a plane of up to 4096x4096 pixels whose nuclei can be found in a smaller copy, the generic
nuclear-only adapter reduces the copy to these bounds, as before (protocol **1.1.0**).
It reduces only the detector copy using anti-aliased bilinear interpolation,
rounds to the input uint8/uint16 type, and restores integer labels to original
coordinates with nearest pixel-centre sampling. A 2221x2221 plane therefore uses
1643x1643 for detection; all quantitative areas and intensities use the original
2221x2221 pixels and the restored labels. There is no averaging of label IDs or
substitution of a different model or threshold. Smaller admitted planes retain
the previous 1.0.0 detector path and results.

Provenance records original/detection shapes and pixel hashes, per-axis scales,
the pixel-centre mapping, interpolation/rounding, and the restored mask hash.
The detection mapping is `(original_coordinate + 0.5) * scale - 0.5`; restoration
selects the corresponding nearest integer label without relabelling. Reducing
detector resolution can change boundaries or miss small nuclei, so researchers
must inspect and correct masks. This is an execution policy, not a scientific
equivalence or accuracy guarantee at the reduced scale. Saved canonical masks
and measurement replay remain in original coordinates.

This conservative admission rule follows one successful published 1536x1739
field and failed 4096x4096 capacity runs with both 2 GiB and experimental 4 GiB
Java heaps; see [the resource benchmark](resource-benchmark.md). It does not
certify every admitted image or a particular cloud instance. Image content,
object density, native TensorFlow memory and other processing stages still
matter. Existing worker time/memory limits remain necessary. Supplying existing
nuclear masks bypasses the automatic-nucleus guard because StarDist is not run;
beyond 4,096 px a side, or with label numbers from 2^24 on, nucleoli are detected in parts that hold whole nuclei.
The admission profile and whether it applied are saved in engine provenance.

Increasing the tile count alone is not a memory-bounded fix. The pinned
[CSBDeep 0.6.0 network](https://github.com/CSBDeep/CSBDeep_fiji/blob/csbdeep-0.6.0/src/main/java/de/csbdresden/csbdeep/network/model/DefaultNetwork.java)
retains the predicted tiles and futures, while
[ImageJ TensorFlow 1.1.9](https://github.com/imagej/imagej-tensorflow/blob/imagej-tensorflow-1.1.9/src/main/java/net/imagej/tensorflow/Tensors.java)
copies output tensors to heap arrays. Both capacity failures occurred in that
conversion. Protocol 1.3.0 therefore gives the network one tile at a time, normalized with the
percentiles of the whole copy (the request's `normalized` switch turns the plugin's own normalization off), and settles
overlaps across the borders itself. How far its nuclei agree with those of one run was measured, not assumed:
[validation](validation.md#detection-in-tiles).

## Scientific behavior

- StarDist normalizes detection copies at configured percentiles and applies
  probability/NMS thresholds. Defaults 1–99.8, 0.5, 0.3 are starting values.
  Tile count is the smallest power of four with nominal tile area at most
  512x512 pixels; StarDist handles overlap. The exact count is saved in provenance.
- Native masks use original coordinates. Detection preprocessing never changes
  measurement pixels.
- Each nucleus gets a separate NCL histogram of **256 equal-width bins between
  its minimum and maximum**, then ImageJ `AutoThresholder.Otsu`; candidate
  membership is the histogram bin strictly above its threshold. This bin rule
  is part of recipe 1.0.0 and is not claimed numerically identical to every
  scikit-image integer-histogram implementation.
- Optional smoothing uses ImageJ GaussianBlur (sigma in pixels, accuracy 0.01).
  Optional touching-object separation uses ImageJ EDM watershed.
  MorphoLibJ labels the remaining 8-connected objects; minimum area applies
  independently within each parent nucleus.
- DAPI-low is an explicit auxiliary method: linear percentile within the nucleus,
  with pixels strictly below the percentile. Uniform signal is indeterminate.
- No-candidate, indeterminate and field failure are distinct. There is no native
  whole-nucleus/top-fraction fallback.
- Supplying edited nuclear labels preserves them exactly and regenerates
  nucleolar candidates. The API must require their review before statistics.
- The legacy recipe has a separate documented downsampling/threshold pipeline;
  its provenance must include the detection-to-original coordinate transform.

## Evidence and remaining validation

Nucleolar status protocol 1.1.0 records recoverable per-nucleus candidate failures
as `processing_failed`. Only a RuntimeException inside that candidate operation
is recoverable: the parent nuclear labels remain intact, any partial child pixels
are cleared, and other nuclei continue. Input/StarDist failures and Java Errors
(including out-of-memory) remain fatal to the field. Measurement protocol 1.1.1
keeps the nuclear values but leaves failed nucleolar/nucleoplasmic quantities
missing. A package-private component-function boundary permits a fixed compiled
test helper to exercise recovery and fatal-error behavior in actual Fiji; the
registered CLI and HTTP recipes cannot supply that function or arbitrary code.
The plugin/model lock is unchanged; each run records the actual bridge SHA-256.

On 2026-10-02, a Windows x64 runtime with Java 21.0.7 and the pinned plugins ran
real headless CPU inference on generated images (removed on 2026-12-28): **9 nuclei and
18 nucleolar candidates**, unchanged source arrays and valid parent containment.
The adapter invocation took approximately 24 seconds on that local machine; this
is a single smoke measurement, not a performance guarantee.

Marked tests also exercise edited nuclei, uniform/no-candidate behavior,
DAPI-low/smoothing/watershed/size filters, and actual ImageJ ROI decoding of
pixel-run rectangles with holes, edges and large object IDs. Run the tests to
record the current result; absent runtime means skipped, never passed.

The clean Windows archive was independently downloaded, SHA-256 verified, installed
into a new runtime directory, and passed all 9 engine/BBBC039 tests in 96.45 seconds
on 2026-10-02. This includes the real CPU engine and exact ImageJ ROI exchange.
No original user Fiji installation was modified.

The GFP-only recipe runs the same DNA detector and explicitly disables nucleoli.
It never transports or measures a fabricated NCL channel.

A count on generated images is not experimental F1 or scientific validation. Private
representative-image comparison and researcher PoC remain separate acceptance
gates. Linux CPU execution is independently evidenced at commit
`f172afbf4396a8a4fb6be839435af375fc9f03bf`: the
[GitHub Linux Fiji/browser job](https://github.com/genellect/cytellect/actions/runs/37021236116/job/110884557308)
installed the hash-checked runtime and passed **6 actual Fiji tests**, with no Fiji
skips, in 42.59 seconds. Its browser flow passed 3 tests; the public-build-without-API
check was intentionally skipped because this job configures an API. The overall
workflow at that commit failed a separate Python type-check step. This evidence
is distinct from a production-host or Docker-runtime smoke. The CI now also
requires building the worker container and running actual Fiji as UID10001 with
a read-only root, private temporary volume, only loopback networking and a denied
outbound connection; that new container check awaits its own recorded result.

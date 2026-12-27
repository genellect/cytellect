# Cytellect

**Get your microscopy publication-ready.**

[![Cytellect](docs/images/readme-hero.webp)](https://cytellect.app/)

[日本語](README.md) · [Product site](https://cytellect.app/) · [Live demo](https://cytellect.app/demo) · [Windows](https://github.com/genellect/cytellect/releases/tag/v0.1.0-local.24) · [Docker](docs/docker-desktop.md) · [Methods](docs/methods.md) · [Documentation](docs/README.md)

Cytellect is an analysis platform for life-science researchers that handles everything from microscopy image analysis to statistical processing and graph output. Image processing uses the pretrained deep-learning models StarDist and Cellpose-SAM, and numerical computation uses Python.

## For contributors

Before contributing, read the following three documents in order, and check the relevant sections for each task. AI agents follow the same documents.

1. [Team development rules](docs/team-development.md#english): workflow, Git and review, research data handling
2. [CONTRIBUTING](CONTRIBUTING.md) (Japanese): setting up and running a development environment, checks before a pull request
3. [Development principles](docs/development-principles.md) (Japanese): principles for calculations, statistics, data, the interface and releases

Other documents are collected in the [documentation index](docs/README.md).

## Architecture

The frontend is built mainly with Next.js and the server side mainly with FastAPI. When the browser requests an analysis, the API stores the settings and job in a database, and a worker runs inference, measurement, statistics and figure generation. The browser retrieves progress and results from the API and handles image and figure editing.

The LLM (Claude) is called through an AI service on Cloudflare Workers. It proposes analysis settings and drafts discussions of saved results. The API validates the proposed settings; they apply only by the researcher's action and then run in the same job pipeline as manual settings. The Windows and Docker editions use the same API and calculation code.

```mermaid
flowchart TB
    Web["Web workspace<br/>Next.js · React · TypeScript"]
    API["Analysis API<br/>FastAPI · Pydantic"]
    State[("Settings, revision history, jobs<br/>SQLite · SQLAlchemy")]
    Files[("Original images, masks, outputs<br/>Private data area")]
    Worker["Calculation worker<br/>One process per job"]
    Models["Image recognition<br/>Fiji / StarDist · Cellpose-SAM"]
    Python["Measurement, statistics, figures<br/>NumPy · SciPy · Matplotlib"]
    Relay["AI service<br/>Cloudflare Workers · D1"]
    LLM["Anthropic Messages API"]

    Web <-->|settings, edits, results| API
    API <--> State
    API <--> Files
    Worker <-->|lease, progress| State
    Worker --> Models
    Worker --> Python
    Models <--> Files
    Python <--> Files
    API <-->|instructions, structured settings| Relay
    Relay <--> LLM
```

API data types are defined with Pydantic, and the frontend TypeScript types are generated from OpenAPI. Analysis settings, masks, measurements, statistics and figures are linked by version, so earlier results and their calculation conditions remain available after a model or setting changes.

### Repository layout

| Directory | Contents |
|---|---|
| [`apps/web`](apps/web) | Web workspace and public site (Next.js) |
| [`packages/analysis`](packages/analysis) | Shared detection, measurement, statistics and figure code |
| [`packages/contracts`](packages/contracts) | API type definitions (OpenAPI) |
| [`services`](services) | Analysis API, calculation worker and LLM relay |
| [`engines`](engines) | Fiji and Cellpose-SAM runtimes |
| [`infra`](infra) | Docker configuration |
| [`scripts`](scripts) | Setup and verification |
| [`tests`](tests) | Tests |
| [`docs`](docs) | Specifications and operations |

## Image recognition and measurement

Nuclei are detected with StarDist in Fiji; nucleoli and cell regions with Cellpose-SAM in PyTorch. Cellpose-SAM is built on SAM ViT-L and separates individual objects from a flow field and a foreground probability.

Subcellular structures are detected by hierarchical instance segmentation inside already-detected parent regions. Cellpose-SAM runs on each parent's background-estimated, normalized crop; candidates that capture the parent itself are discarded, and Multi-Otsu, distance transforms and watershed refine the boundaries.

Detection masks are stored as integer labels in the same coordinate system as the original image. Each nucleolus carries its parent nucleus ID, and outline display, manual correction and area/intensity calculations all refer to these labels. Detection and display images are kept separate from the original measurement pixels, so background removal or normalization applied to the detection copy does not change the measurement input.

The Fiji/TensorFlow Java and Cellpose-SAM/PyTorch inference environments are independent. Each pins its dependencies and models and verifies their hashes at run time.

Fine-tuning uses stained images with ground-truth labels and corrected instance masks. Training data is collected widely across subjects, stains, imaging methods, instruments and laboratories; the current nucleolar fine-tune comes from a single experiment and is not used by default. Cellpose-SAM is adapted separately for nucleoli and cytoplasm and evaluated for boundary accuracy, over-segmentation and merge errors with specimens and imaging batches kept apart. Training data, weights and inference settings are versioned together.

## Web workspace

Image editing runs on SVG and uses the original image coordinates, including during zoom and pan. Drawn, split and merged outlines and Undo/Redo results are saved to the mask, and selections in the measurement table are linked to regions on the image. Statistics and figures can also open the images and regions used in their calculation.

The graph editor imports Matplotlib SVG and maps axis and series selections to an editing panel. Changing colors or axes only redraws the figure; it does not rerun measurements or tests. Imported SVG is stripped of executable elements and external references, and element IDs are separated so that multiple figures do not collide.

Asynchronous responses are displayed only when their analysis target and settings version match the current screen. A calculation started before a settings change that finishes late does not overwrite the result being edited.

## LLM and analysis settings

With the researcher's consent, an analysis proposal sends the goal, channel names and recorded stains, each field's name and records, the name of the folder chosen when images were added and the folder and file names inside it, the experiment design's run and group names, display-scaled previews of one representative field (can be turned off in settings) and the current settings. A discussion sends the result summary, metric definitions, group and run names, aggregated values and test results. Paths above the chosen folder are never sent.

A proposal contains detection conditions, measurement items, selection, statistics and figure settings. The API validates types, numeric ranges and correspondence with registered channels. An answer changes no setting and runs no analysis: validated settings apply only by the researcher's action (apply the settings, apply and try, apply and run). A trial or a run makes detection candidates through the same job as manual settings, and the researcher adopts the candidates. Measurements and statistics are computed only by the shared implementation (`packages/analysis`).

External API spending is managed by the relaying Cloudflare Worker and D1. Costs are reserved before each call and settled afterwards, both atomically. Unsettled reservations count toward the usage limit.

## Statistics and output

Measurement and statistics use NumPy, SciPy, pandas and statsmodels. Cells, fields, specimens and independent experimental units are aggregated separately before group comparisons, paired comparisons and correlation analysis. Object selection, exclusions, missing values and comparison conditions are recorded with the results.

Saved comparisons are drawn as publication figures by default: every data point, each run, the mean of runs, the saved effect and P value, optional representative images with one shared display range, outlines and a scale bar, and an English legend draft, at the printed panel size with the bundled Liberation Sans. Point placement is deterministic and output metadata is fixed. SVG keeps text editable, PDF embeds fonts and PNG is 600 dpi. Exports include input hashes, the masks used, settings and environment information, and a recalculation script.

## Jobs and data management

Jobs are persisted in the database, and request IDs prevent duplicate execution. The worker follows dependencies and reuses existing results whose conditions match. Leases are acquired with compare-and-swap and verified again when results are committed, so a stale worker cannot overwrite newer results.

Each run uses its own working directory and child processes. Cancellation or exceeding time or memory limits stops only that run's process group.

Settings updates are checked against the requester's version and return `409` on conflict. Mask corrections are saved as new versions, and the measurements, statistics and figures that depend on that mask are marked for update.

## Security and research data

Cytellect handles unpublished research data, which is highly confidential, while publishing its code as open source and operating cloud features used by research labs. Its handling of research data and its security are therefore set out explicitly.

Research data is never kept in the cloud, and updates are verified by signature, so a compromise of the cloud services or the repository cannot reach stored research data or users' PCs. The design in detail and how to report a vulnerability are described in [SECURITY.en.md](SECURITY.en.md).

## Distribution

The web UI is hosted on Vercel and the AI service on Cloudflare Workers. The analysis API and calculation environment are deployed separately and distributed with Docker and a Windows launcher.

The Docker edition runs the web UI, API and calculation worker in separate containers, with a non-root user, a read-only root filesystem and reduced privileges. The calculation worker has no network access.

The Windows edition builds a dedicated Python/Fiji environment, and its in-app update verifies the signature and hashes before installing. The launcher listens on `127.0.0.1` and establishes the owner's session. Updates keep research data in place and retain the previous version until the new version has started successfully.

## Development

### Local development

Use Python 3.12, Node.js 24, pnpm 11.19.0 and uv. On Linux, including WSL Ubuntu, one script installs the pinned tools, the figure font, dependencies, Fiji and the test browser:

```bash
bash scripts/linux_setup.sh
source ~/.local/share/cytellect-dev/env.sh

export CYTELLECT_DATA_DIR=~/cytellect-data CYTELLECT_SECURE_COOKIES=false
uv run cytellect invite --hours 24
uv run cytellect serve      # terminal 1
uv run cytellect-worker     # terminal 2 (same environment variables)
pnpm dev                    # terminal 3
```

CI covers types and API contracts, numerical calculations, real Fiji with browser integration, Windows setup and dependency audits. Statistical results are checked against independent closed-form or exhaustive calculations. For the Windows edition, CI also installs the distributed ZIP and verifies browser operation and recalculation.

```bash
python3 scripts/dev.py check
```

### Cloud development

In Claude Code or Codex cloud environments, register the setup script below in the environment settings. Detailed steps, including installing Fiji, are in [CONTRIBUTING](CONTRIBUTING.md) (Japanese).

| Tool | Setup script |
|---|---|
| Claude Code | `bash cytellect/.claude/cloud-setup.sh` (the script starts in the parent directory of the checkout) |
| Codex | `bash .codex/setup.sh` |

## License

The code and our own images, figures, videos and 3D assets are open source under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0). Anyone who distributes a modified version, or offers one over a network, must publish its source under the same license. Third-party components are subject to their own licenses.

| Component | License | Handling |
|---|---|---|
| Fiji | GPL-3.0 (Bio-Formats: GPL; MorphoLibJ: LGPL-3.0) | Not included in the repository or the Windows setup ZIP; downloaded from the official source during setup (for Docker, when the image is built). The Windows installer bundles the official distribution unmodified (as it does Python and the packages), with the license texts in the installer and its receipt; for each component whose license requires source (GPL, LGPL and similar), the source of exactly the bundled version is attached to the same release as `Cytellect-<version>-gpl-sources.zip`; for the 42 whose source cannot be fetched, only the upstream source location is given ([third-party software](docs/oss.md#corresponding-source-for-gpl-and-similar-licenses)). Run as a separate process |
| Cellpose dependencies (fastremap, fill-voids) | LGPL-3.0 | Used unmodified |
| PostgreSQL driver (psycopg) | LGPL-3.0 | Used unmodified, by the API of the Web service alone, which is in preparation. Not in the Windows and Docker versions |
| Pretrained models (StarDist, Cellpose-SAM `cpsam_v2`) | BSD-3-Clause (declared in the StarDist model repository and the `cpsam_v2` model card) | Downloaded from the official source during setup and verified by SHA-256 |
| Fine-tuned weights | Not published (owner decision, 2026-12-20); the upstream `cpsam_v2` is BSD-3-Clause | Versioned in a private repository and used inside the cloud GPU image. Cellpose's copyright notice and a statement that the weights were modified stay with the weights |
| Public images | CC0-1.0 (BBBC007, BBBC039, JUMP), CC BY 3.0 (BBBC013), 4DN public data use policy | Sources are recorded. 4DN original images are not redistributed |
| Landing-page photos, logos in figures | Pexels and Unsplash licenses; trademarks of their owners | Logos are used only to identify the software |

CI records dependency licenses as an SBOM. Per-model records of software, weights and training data are in [Third-party software and weights](docs/oss.md).

## Developer

Cytellect is developed primarily by Yuto Matsui ([@genellect](https://github.com/genellect)). The developer works as a systems engineer and is also involved in molecular biology research. The developer's background is available on the [portfolio](https://yuto-matsui.com/).

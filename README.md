# TaxaMask - Morphological Body-Part Mask Annotation, Evidence Review, and 3D Morphology Workbench

[![DOI](https://zenodo.org/badge/1264598942.svg)](https://doi.org/10.5281/zenodo.20619867)

**TaxaMask** is an open-source desktop workbench for mask annotation of external and internal biological morphological structures. It brings literature evidence, human review, AI-assisted annotation, model training, and result feedback into a traceable loop, allowing models to keep improving on real research data and gradually take on more repetitive annotation work.

## A Note From The Author

We are already in the age of agents. If the long sections of this README feel endless, feel free to throw them at an agent and ask it what matters for your own taxon, dataset, or workflow. For humans, let me say a few things first.

First, I am a taxonomist. As an undergraduate, much of my work was counting all kinds of insects and doing coarse classification. I knew a little about many things, but was not really an expert in any one of them. Back then, my biggest wish was to automate this kind of tedious work. That is how this project gradually came into being.

The core idea of TaxaMask is to use AI to reduce as much repetitive human work as possible. You can see that first in body-part annotation: the VLM pre-annotation button can hand rough body-part proposals to a multimodal model, and SAM or other models can continue from there to produce mask drafts. What researchers mostly need to do is review AI-generated content, correct it, stack up more datasets, and let the model keep learning how to annotate. In the end, the hope is to hand more and more repetitive annotation work to AI.

Reducing repeated work also appears in another place: I have tried to get rid of the old professional-software habit of forcing people to read huge manuals that make you want to close the program immediately. TaxaMask directly embeds an Agent Center similar in spirit to tools such as Codex and OpenCode. If anything about TaxaMask is unclear, just ask it; it has the whole TaxaMask source tree in front of it, and with your confirmation you can ask it to change the local repository however you want. You can use it to adjust configuration for your own taxonomic group, change the prediction model you want to use, or even turn your local TaxaMask into a soft pink version if you like. If you edit things until TaxaMask no longer starts, that is not the end of the world either. Ant-Code still has a fallback Dashboard where you can manage historical sessions and ask the agent to help inspect and fix the problem; it does not depend on the TaxaMask main window launching successfully.

As for micro-CT, the TIF entry in the interface came from seeing the release of impressive datasets such as AntScan. I was thinking that such high-resolution micro-CT data are excellent research material, whether for external or internal morphology. Since I had already made an automatic annotation route for external structures, why not try internal structures too? That is where the TIF path and its 3D volume rendering workflow came from: viewing volume data, locating parts, drawing more precise volume masks, exporting local-axis reslices, and feeding reviewed volume labels back into training and prediction.

Of course, AI output is draft material first, not a conclusion. TaxaMask tries to keep source data, human decisions, model predictions, and training exports connected, so you can look back and see how a result was made, and also feed confirmed data back into the model so that it bothers you a little less next time.

## Formal Overview

Originating from real-world ant taxonomy research and designed for morphology-based taxonomic groups beyond ants, TaxaMask connects taxonomic literature, specimen images, STL-rendered morphology views, AI-assisted mask drafts, human review, model training, and dataset export in one traceable pipeline. It supports Segment Anything (SAM) draft masks, Vision-Language Model (VLM) first-mile proposals, parent/child body-part annotation, and provenance-aware export to multimodal JSONL, COCO, and YOLO-style datasets.

The current `main` branch is the active v2.x line. It keeps the 2D/STL morphology and PDF evidence workflows as the core public use case, while also integrating the embedded Agent Center and the newer TIF/CT 3D workbench in one maintained branch. The TIF/CT route has been developed and tested mainly with AntScan ant CT data. Its data structures are not hard-coded to ants, but broad multi-taxon validation is not yet claimed.

## Visual Overview

![TaxaMask workflow overview](docs/assets/readme/figure_1_taxamask_workflow.png)

TaxaMask keeps source materials, candidate images, AI drafts, human-confirmed labels, exported datasets, and model feedback connected through project records. Researchers can move from literature screening and image extraction to annotation, review, training, prediction checking, and dataset export while preserving provenance.

![TaxaMask public interface overview](docs/assets/readme/figure_2_taxamask_ui_overview.png)

The public interface centers on practical workflow entries: Agent Center for local workflow help, PDF Evidence for literature material, candidate review for screening imported images, 2D/STL Morphology for reviewable mask annotation, and TIF Volume for internal 3D morphology work.

## Core Workflows

TaxaMask has the following connected research routes. The development workspace also includes an independent [Species and Individuals workbench](docs/instance_workbench_zh.md), with per-individual species labels, SAM-assisted masks, detection/classification/segmentation adapters, external backend settings, and a draft-only agent interface. See its [validation record](docs/validation/instance_workbench_validation_zh.md) for current checks and limits; this is not a claim of biological recognition accuracy.

```text
PDF evidence
  -> daily monitoring or focused topic search
  -> evidence-based shortlist and deep reads
  -> selected-paper or batch open-access acquisition
  -> figure/caption extraction
  -> candidate review
  -> traceable literature evidence

2D / STL morphology
  -> parent and child part annotation
  -> AI drafts and human review
  -> training dataset export

TIF / CT internal morphology
  -> specimen import
  -> full-volume coarse ROI location
  -> full-volume freehand mask key slices
  -> part volume and part mask creation
  -> 3D preview and local-axis reslice export
  -> label-schema based part/reslice annotation
  -> reviewed manual_truth and train-ready samples
  -> Blender-ready STL export from reviewed label volumes
  -> TIF backend dataset preparation, training, and prediction
  -> prediction review in draft label layers with raw_ai_prediction_backup

Species and Individuals
  -> multiple individuals and species per image
  -> boxes, polygons, or SAM-assisted masks
  -> human confirmation and image completeness review
  -> grouped dataset export, training, and prediction review

Agent Center
  -> workflow inspection
  -> error explanation
  -> profile and backend help
  -> code changes after researcher confirmation
```

The program is designed around human-reviewed morphology data. AI outputs, imported predictions, and automated suggestions remain draft material until a researcher accepts them.

## Training Traceability and Recovery

Maintained 2D, Blink, TIF, nnU-Net, and Local Axis training entries now share a SQLite-backed run ledger. Each run records the effective configuration, verified inputs, actual train/validation split, initial and output weights, backend and code versions, status, artifacts, and an editable researcher note. Notes describe purpose or importance; they do not create a separate "formal" versus "temporary" training mode and cannot rewrite recorded facts.

Training stops when a required source, reviewed label, configuration snapshot, or weight no longer matches its recorded fingerprint. The recovery view can recheck the files, relocate an unchanged file, register an intentionally changed file as a new data version with a note, or export a redacted diagnostic. Unreviewed AI predictions remain excluded from training throughout recovery.

The 2D and Blink GUI preflight performs both pre-training full-content verification passes in a background worker. It shows the current file, completion percentage, read rate, and estimated time remaining, and can be cancelled without starting training or leaving a run falsely marked as active. A selected image group verifies only its actual source/label inputs plus shared schema, configuration, and selected starting weights. The transition-time pass is intentionally retained because file metadata alone is not proof that the bytes are unchanged. Before a run is marked successful and pending weights become active, those bound inputs are checked once more; a persistent external change fails the run.

The main 2D inference path also emits stage-level diagnostics through the existing runtime log system. Locator, crop, expert routing, SAM, and assembly decisions can be inspected without storing source images, full masks, API credentials, or private absolute paths in the diagnostic events.

## 2D / STL Morphology Workbench

The 2D/STL workflow is TaxaMask's most mature annotation route. It is intended for researchers who need to turn specimen photographs, taxonomic plates, microscope images, or rendered STL/mesh views into auditable body-part masks and training datasets.

TaxaMask organizes morphology material by review state: source material, candidate material, AI draft, human-confirmed label, model prediction, and exported dataset are kept distinct in the project record. PDF figures, captions, literature trait descriptions, specimen images, STL-rendered views, VLM boxes, SAM masks, external backend predictions, and human masks can enter the same review chain without being merged automatically into training truth.

Current 2D/STL capabilities include:

- Importing ordinary morphology images and STL-derived rendered views into the Labeling Workbench.
- Treating STL views as reviewable 2D morphology images while preserving specimen/view provenance.
- Parent-part and child-part body-structure annotation for hierarchical morphology work.
- Editable body-part vocabularies through profiles, so a lab can adapt labels for insects, ants, arthropods, plants, or other morphology-based groups.
- VLM first-mile draft boxes and optional SAM-assisted draft masks.
- Human review loops for AI drafts, locator predictions, child-part experts, and external model outputs.
- Route-specific child-part refinement through Blink, heatmap Blink, or external Blink-style backends.
- SQLite-backed 2D project storage for large annotation and review projects, with legacy JSON migration support.
- Dataset export to multimodal JSONL, COCO, and YOLO-style formats for computer-vision, VLM, or custom fine-tuning workflows.

TaxaMask is centered on masks, body-part labels, and traceable training data. Keypoint or landmark workflows should be treated as profile-specific extensions rather than the default export contract.

## PDF Evidence and Provenance

TaxaMask includes a literature evidence route so morphology datasets can stay connected to the publications and figure sources that motivated them.

Current PDF and evidence capabilities include:

- Daily literature monitoring, focused topic searches, evidence-based shortlists, and lawful open-access PDF acquisition through the embedded `taxonomy-paper-finder` Agent skill.
- Metadata-first discovery with confirmation before download; reviewed selections default to deep-read papers instead of downloading every candidate.
- Search, screening, digest, metadata, and download manifests that preserve both recommendation evidence and source audit.
- PDF literature screening with editable taxonomy profiles.
- Figure and caption extraction with accepted and needs-review output folders.
- Literature trait-description extraction into provenance-backed `taxon -> part -> description` records.
- Candidate review before images enter a morphology project.
- Headless tools for PDF screening, candidate generation, VLM review, and export workflows.

PDF harvest and extraction outputs are evidence and candidate material. They use open metadata and legally exposed PDF links, and they should not become 2D/STL training truth or TIF `manual_truth` without researcher review.

## Body-Part Vocabulary and Adaptation

TaxaMask uses editable profiles so a project can bridge general organism terms, insect and arthropod body-part names, and taxon-specific labels. In insect or ant workflows, searchable body-part terms may include head, thorax or mesosoma, abdomen or gaster, antennae, mandibles, legs, wings, appendages, and other fine-grained specimen structures.

Other taxa can use the same workflow pattern by adapting profiles, reviewing small batches first, and validating model behavior before scaling up.

![Human-in-the-loop annotation cycle in TaxaMask](docs/assets/readme/figure_3_human_in_the_loop_cycle.png)

TaxaMask treats VLM boxes, SAM masks, locator predictions, TIF proposals, and external backend outputs as draft material until a researcher reviews them. This keeps AI assistance useful while keeping generated candidates separate from ground-truth labels.

![Ant morphology reference workflow](docs/assets/readme/figure_4_ant_morphology_case.png)

TaxaMask is currently most extensively validated on ant morphology workflows. In the reference case, it was used to organize literature screening, image extraction, VLM first-mile pre-annotation, human review, parent-part annotation, training, prediction review, and dataset export.

## Who Should Use TaxaMask?

TaxaMask is intended for researchers and research groups who need to:

- Annotate organismal body parts with masks for morphology, taxonomy, biodiversity, or phenomics projects.
- Build human-reviewed segmentation datasets from specimen images, taxonomic plates, microscope images, or rendered STL morphology views.
- Link taxonomic trait descriptions, figure captions, specimen images, AI drafts, model predictions, and final labels in one auditable project.
- Use SAM, VLM, Locator, Blink, or external backend outputs as reviewable drafts rather than unverified ground truth.
- Export multimodal JSONL, COCO, or YOLO-style datasets for computer-vision, VLM, or custom fine-tuning workflows.
- Adapt the same workflow to a new taxon, body-part vocabulary, local model backend, or lab-specific annotation route.
- Extend the workflow to internal morphology when TIFF stacks or CT-derived volumes need 3D inspection, part-volume extraction, local-axis reslicing, or volume-segmentation training and prediction.

## TIF / CT 3D Workbench

The TIF/CT workflow extends TaxaMask from external morphology images into internal volumetric morphology. It is intended for TIFF stacks or CT-derived volumes where the original scan direction, specimen posture, and target structure orientation vary between samples.

Current TIF/CT capabilities include:

- Importing either one multipage TIFF stack or a researcher-selected subset of single-plane `.tif`/`.tiff` files as one specimen. Selected slice files are naturally ordered by filename and recorded in a project manifest before they enter the working volume.
- Building the project working volume in a background task with truthful read, flush, finalize, and project-save progress. The working volume is first written to `image.ome.zarr.building` and is exposed as `image.ome.zarr` only after the disk write completes, so an interrupted import cannot look like a usable specimen volume.
- Viewing the full volume and extracted part volumes.
- Drawing full-volume key-slice ROI rectangles as a coarse crop and location tool.
- Drawing full-volume freehand contour key slices as the precise part-mask tool.
- Previewing contour auto-fill in the full volume, then confirming the ROI to create both the part image and its part mask.
- Reviewing or refining masks inside extracted part volumes when needed, without introducing a third part/subpart level.
- Background Z/Y/X slice extraction and normalization for large volumes, with rapid navigation coalesced to the latest requested slice instead of blocking the Qt interface on every intermediate position.
- GPU 3D volume preview with background texture preparation, cache reuse, clipping, transfer-function presets, themed clear colors, and section inspection.
- ROI high-detail 3D inspection for checking local structures without editing source data.
- Metadata-only TIF registration followed by explicit working-volume materialization for large stacks.
- SQLite-backed TIF project indexing with volume, mask, and export data kept as sidecar files.
- Compact label-volume storage that selects the smallest safe integer dtype for the actual label-ID range and rejects overflow before data is written.
- Backend-owned, on-demand materialization for nnU-Net v2: required NIfTI files are generated when needed instead of pre-exporting every generic exchange format.
- Content-addressed materialization reuse, hard-link reuse where the filesystem permits it, and a disk peak preflight before large external-backend runs begin.
- A storage-management panel for read-only occupancy analysis, auditable cleanup-plan generation, embedded-Agent handoff, and opening the latest report. Registered reproducible caches may enter a recoverable cleanup lifecycle; source TIFFs, reviewed truth, model weights, experiment contracts, and unregistered historical files remain protected by default.
- Z/Y/X slice navigation for multi-direction review.
- Local Axis Reslice for a selected part volume.
- Source Z-axis display as a locked reference.
- Editable output Z-axis for the reslice direction.
- Roll reference point pair for orientation standardization.
- Explainable high-risk ordering in the existing Local Axis review queue, while preserving the original and confidence-based sort modes.
- Resliced grayscale TIFF export, with metadata JSON.
- Optional mask TIFF export when a part mask is available.
- Blender 5.0-compatible STL export from revision-verified `manual_truth`: trusted physical spacing produces a millimeter measurement mesh; unknown spacing produces an explicitly named `unitless` observation mesh. Optional smoothed copies are display-only and never measurement artifacts.
- SQLite-backed mesh export history, source/STL hashes, interruption recovery, recheck, retry, and explicit cleanup for incomplete exports; mesh JSON sidecars are not used as project state.
- Training-material records that capture manual part extraction and local-axis decisions.
- Label schema import/export/binding so several specimens can share the same numeric labels.
- Brush, eraser, and auto-fill assisted label editing on part volumes and local-axis reslices.
- Explicit review promotion from editable labels to `manual_truth`; AI predictions are never training truth by default.
- Train-ready sample selection across part volumes and reslices, with whole-volume fallback when a project has no part/reslice truth.
- Backend-neutral TIF `prepare_dataset`, `train`, and `predict` actions. The bundled preset targets nnU-Net v2, while editable commands allow MONAI or custom 3D segmentation backends.
- TIF model-library records with selectable trained-model manifests for later prediction runs.
- Prediction import into reviewable label layers: `editable_ai_result` for part/reslice predictions, and a pending-review top-level edit layer for whole-volume predictions, with `raw_ai_prediction_backup` retained for audit and recovery.

The local-axis workflow is intentionally generic. The first validated template is brain/head oriented, but the module is named **Local Axis Reslice** and stores general local-frame metadata rather than brain-only fields.

Implementation note: the TIF/CT 3D preview is an independent TaxaMask implementation built for the PySide6 / PyOpenGL TIF workbench. It uses common GPU volume-rendering ideas such as 3D textures, transfer mapping, ray marching, clipping, and section inspection. The interaction target is informed by established scientific volume-visualization tools, including Drishti.

## Local Axis Reslice Concept

A reslice is saved under a specimen part, not as a modification of the original TIFF.

```text
specimen
  -> parts
     -> head
        -> mask
        -> contours
        -> reslices
           -> reslice item
              -> image.tif
              -> metadata.json
              -> mask.tif, when available
```

The original TIFF stack remains unchanged. A reslice records:

- source volume and part volume identity
- source Z-axis reference
- editable output Z-axis
- local frame: origin, x axis, y axis, z axis
- roll reference point pair
- spacing and interpolation settings
- export paths and provenance metadata

Grayscale image reslicing uses linear interpolation. Mask and label reslicing use nearest-neighbor interpolation.

## Reviewing multiple structures in a 2D image

Use **New instance** for a second object of the same category. Use **Add fragment** for a disconnected visible section of the same object. Right-click a structure in the tree to set a project color shared by all its instances. Visibility applies to that category in the current image. Marking a part as out of view, uncertain or absent preserves its outlines and excludes them from built-in training.

The default export includes reviewed instances with all fragments confirmed. COCO keeps the fragments together. YOLO segmentation stores them on separate lines with a grouping record in `instances.json`. Explicit visibility decisions appear in `visibility.json`.

Open **Trait review** in the 2D annotation sidebar to compare a selected outline with its source passage. Projects containing translations can show the original, Chinese, or both. Related passages and notes are separate from the direct evidence for a part.

Press **F8** to move the current image into the **Rework** group and continue reviewing the source group. This keeps its existing annotations. Finish or cancel the current drawing before moving an image.

## Agent Center

Open the resizable floating chat from a workbench to keep the image in view. It shares the home panel's conversation and unsent text. The black and gold theme is currently the only selectable theme.

TaxaMask includes the first-party Ant-Code Agent Center under `vendor/ant-code/`. It helps inspect project state, explain errors, review profiles, and make code changes after confirmation.

Use **Computer control (电脑操控)** next to Settings in the embedded chat to check, pause, take over, resume or stop managed actions. With TaxaMask focused, press **Ctrl+Shift+F12** to take over from a workbench. This affects Ant Code sessions under the same OS account. Settings → Network controls browser and desktop access, keyboard and mouse input, screenshots, and sending screen images to the current model. The desktop driver targets Windows and macOS. Browser automation requires local Edge, Chrome or Chromium. [Computer control and literature retrieval](docs/architecture/agent_center_integration_zh.md)

In each annotation workbench, **Ask Agent** prepares the current workbench context. The adjacent image button adds a copy of the original image, current TIF/CT slice, or visible annotation canvas. Review the thumbnail and remove it if needed before sending. Browser mode uses the system clipboard. Sending stores attachments in the Agent Center workspace under `ant-code-uploads/` and sends image content to the configured model service. Check the provider before sharing unpublished material. Model suggestions require human review.

The Agent Center automatically discovers the bundled general coding/review Skills, the TaxaMask PDF evidence and taxonomy literature Skills, the Chinese-first Paper Distill Skill, and the Windows-oriented Unsloth Studio fine-tuning Skill. Their source repositories, local adaptations, licenses, and validation commands are recorded in `skills/EMBEDDED_SKILLS.json`.

On Windows, the Dashboard is embedded in the TaxaMask window. Linux, macOS, and WSL use the same local Dashboard in the system browser by default, avoiding platform-specific Qt WebEngine/OpenGL shutdown problems while keeping projects, sessions, and Agent context on the local machine.

Agent model credentials and private gateway settings are local runtime configuration. They are not included in this repository. The embedded runtime is pointed at:

```text
AntSleap/config/taxamask_ant_code.config.json
```

The GUI can start without API keys. Model-backed chat, VLM drafts, and external routes require local configuration on the user's machine.

## Data Boundary

TaxaMask is source code and public workflow documentation. Private CT stacks, local project files, exported results, model weights, runtime settings, API keys, and internal planning notes should stay on the user's machine and are ignored by default.

## Installation

TaxaMask is distributed as source-based research software.

Validated target environments:

- Windows 10/11 for the main desktop workflow.
- Linux workstations for CUDA training and batch processing.
- macOS can be tried for lightweight CPU review, but Apple Silicon acceleration is not a validated target.

Prerequisites:

- Git, or a GitHub ZIP download.
- Conda or another Python environment manager.
- Python 3.12.
- Node.js 22.18 or newer for the Agent Center dashboard. The setup command below places it in the Python environment, so Windows does not depend on whichever `node.exe` happens to be first on PATH.

Clone the maintained main branch:

```bash
git clone https://github.com/wicm84266964/TaxaMask.git
cd TaxaMask
```

For the frozen preprint-submission state, use the `preprint-submission` branch or the `v1.4.0` release:

```bash
git clone --branch preprint-submission --single-branch https://github.com/wicm84266964/TaxaMask.git
cd TaxaMask
```

Create and activate a Python environment:

```bash
conda create -n taxamask python=3.12
conda activate taxamask
```

Install PyTorch first. For CPU-only testing:

```bash
pip install -r requirements-torch-cpu.txt
```

For NVIDIA CUDA 12.1:

```bash
pip install -r requirements-torch-cu121.txt
```

Then install the base dependencies:

```bash
pip install -r requirements.txt
```

Prepare Agent Center Node.js inside the active Python environment, then install its packages:

```bash
python scripts/ensure_agent_node.py --npm-ci
```

On Windows this writes `node.exe` next to the environment's `python.exe`. A Node 22.14 install in `Program Files` is not used, because the embedded agent requires 22.18 or newer. `启动TaxaMask.bat` runs the same preparation before opening the workbench.

Optional SAM-assisted 2D annotation requires a SAM checkpoint placed at:

```text
AntSleap/weights/sam_b.pt
```

Model weights are not included.

## Run

From an activated environment:

```bash
python AntSleap/main.py
```

Windows users can also run:

```bat
启动TaxaMask.bat
```

Linux or WSL users can run:

```bash
bash ./启动TaxaMask.sh
```

If source-code changes prevent the GUI from starting, launch the Agent Center recovery dashboard directly:

```bash
node vendor/ant-code/src/cli/index.ts dashboard --project . --port 7410
```

On Windows, `启动AntCode修复面板.bat` uses this recovery route.

### TIF / CT GPU Notes

The TIF/CT volume preview works best when the Python interpreter is assigned to a dedicated NVIDIA GPU, but integrated graphics and CPU-only installations remain supported for review. On Windows, the embedded Agent uses automatic WebEngine hardware composition so integrated graphics can keep browser rendering from competing with TIF work on the CPU. If a graphics driver causes WebEngine artifacts or startup failures, set `TAXAMASK_QTWEBENGINE_RENDERING=software` before launch, or use the Agent's external-browser action. On Windows laptops or desktops with both integrated graphics and an NVIDIA card, set the selected `python.exe` to **High performance** in Windows Graphics settings or NVIDIA Control Panel. The `启动TaxaMask.bat` launcher searches the `taxamask` Conda environment before the older `antsleap` environment, so update any `TAXAMASK_PYTHON_EXE` override if the environment name changed. After opening a TIF project, check the volume preview status line: it reports the active OpenGL renderer and makes integrated-GPU or CPU fallback visible.

For very large full volumes, TaxaMask now opens on a Z slice and prepares the first 3D overview in the background. Full-volume first views are bounded to a 512-voxel maximum dimension on OpenGL renderers and 128 on the CPU fallback; explicit ROI/detail inspection can still request finer local previews. This policy protects interface responsiveness and memory headroom, but it does not make a slow external mechanical disk read like an SSD. Keeping the TaxaMask project on an SSD is recommended because the reusable working volume is stored under `specimens/<specimen_id>/working/image.ome.zarr`; the source TIFF may remain on the external disk.

## Repository Layout

```text
AntSleap/                  Python package and Qt workbenches
AntSleap/core/             Project, TIF, extraction, export, and backend logic
AntSleap/ui/               Desktop UI, 2D labeling, PDF, TIF, and Agent panels
core/pdf_processor/         PDF screening and extraction logic
tools/agentic/              Headless PDF, candidate, VLM, and export tools
tif_blink/                  TIF-local model route experiments and helpers
tif_blink_nnunet/           nnU-Net oriented TIF helper route
screener_configs/           PDF screening templates and examples
multimodal_configs/         Figure extraction and review profiles
part_description_configs/   Literature trait-description extraction profiles
json_projects/templates/    Clean project templates
docs/contracts/             Public backend, TIF volume-segmentation, and TIF local-axis contracts
vendor/ant-code/            First-party Agent Center runtime
tests/                      Unit and workflow tests
TaxaMask使用手册.md           Chinese user manual
```

The internal package name `AntSleap` is kept for runtime stability and as a tribute to the SLEAP project that inspired the original direction. The public project name is TaxaMask.

## Typical Workflows

PDF evidence route:

1. Start from an existing PDF folder, or use `taxonomy-paper-finder` for daily monitoring, a focused topic search, selected-paper acquisition, or lawful batch harvest.
2. Configure or adapt a PDF screening profile.
3. Extract figures, captions, and literature trait descriptions.
4. Review accepted and needs-review outputs.
5. Import useful candidates into TaxaMask projects.

2D / STL morphology route:

1. Import specimen images or rendered STL views.
2. Annotate parent and child morphology structures.
3. Treat VLM, SAM, and model predictions as drafts.
4. Confirm labels manually.
5. Export training datasets.

TIF / CT route:

1. Open an AntScan or other multipage TIFF stack, or select the required single-plane TIFF files from a slice directory.
2. Create a specimen part with ROI and key-slice masks.
3. Extract a part volume.
4. Review the part in 3D and multi-direction slices.
5. Copy the source Z-axis into an editable local output axis.
6. Set roll reference points for orientation standardization.
7. Export the resliced part TIFF and metadata.
8. Bind a label schema for the current part or reslice.
9. Paint, erase, or auto-fill labels, then save and review them as `manual_truth`.
10. Mark reviewed samples as train-ready.
11. Prepare a training dataset and train through the nnU-Net v2 preset or a custom TIF backend command.
12. Select a trained model manifest, run prediction, and review the imported prediction layer before accepting it as truth.

## External Backend Contracts

- [Parent-part external backend contract](docs/contracts/external_backend_contract_v1.md)
- [Child-part Blink external backend contract](docs/contracts/external_blink_backend_contract_v1.md)
- [TIF volume-segmentation backend contract](docs/contracts/ant3d_tif_backend_contract_v1.md)
- [TIF local-axis backend contract](docs/contracts/tif_local_axis_backend_contract_v1.md)

External backend predictions are review candidates. They should not be treated as confirmed training truth until checked by a researcher.

The TIF volume-segmentation contract covers label-volume dataset preparation, training, and prediction. The TIF local-axis contract is separate and covers ROI/frame proposals for reslice orientation.

## Documentation

- [Chinese user manual](TaxaMask使用手册.md)
- [Platform setup](docs/platform_setup.md)
- [PDF screening profile guide](docs/PDF筛选profile适配说明.md)
- [Figure extraction and multimodal profile guide](docs/图文提取与多模态profile适配说明.md)
- [External backend contracts](docs/contracts/)

## Keywords

taxonomy morphology annotation, biological image annotation, taxonomic literature evidence, PDF figure extraction, caption extraction, AI-assisted annotation, human-in-the-loop review, training dataset construction, COCO export, YOLO export, VLM pre-annotation, SAM-assisted annotation, STL morphology review, CT morphology, TIFF stack, TIF workbench, AntScan, 3D volume preview, GPU volume rendering, part volume extraction, key-slice mask interpolation, local-axis reslicing, morphology segmentation, internal morphology, ant taxonomy, Formicidae, biodiversity informatics, Agent Center

## Citation

If TaxaMask helps your research, please cite the software release:

```text
TaxaMask: a taxonomy-oriented morphology annotation, evidence review, and dataset workbench.
Zenodo DOI (all versions): https://doi.org/10.5281/zenodo.20619867
```

## License

TaxaMask source code is licensed under the GNU Affero General Public License v3.0. Commercial use is allowed under the license, but modified versions and network services must comply with AGPLv3 source-disclosure obligations. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

The bundled Ant-Code Agent Center under `vendor/ant-code/` is first-party TaxaMask source code. The directory name is retained for runtime layout compatibility; it should not be interpreted as a third-party dependency or excluded from attribution for the TaxaMask project.

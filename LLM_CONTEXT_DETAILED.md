# TaxaMask LLM Context

> Target: embedded AntCode agents, advanced LLM assistants, and developers maintaining the current TaxaMask `main` / v2.x line.
> Last synchronized: 2026-09-05 for TaxaMask v2.6.0.

This file is the current-state handoff document. It is not a changelog. Do not append dated development logs here. Keep it focused on the program state that an agent needs in order to diagnose, modify, and safely operate TaxaMask.

## 1. Product Scope

TaxaMask is a desktop research workbench for morphology annotation, literature evidence handling, model-assisted review, and dataset export.

The current maintained line contains three user-visible workflow routes:

- PDF evidence route: literature screening, figure/caption extraction, text part-description extraction, SQLite evidence databases, and reviewable candidate images.
- 2D/STL morphology route: specimen images, PDF-derived candidates, STL-rendered 2D views, VLM/SAM drafts, parent/child part annotation, Blink experts, external model backends, and COCO/YOLO/JSONL export.
- TIF/CT route: continuous TIFF stack import, TIF specimen projects, material/label layers, part ROI and part volume extraction, GPU volume preview, Local Axis Reslice, reviewed part/reslice annotation, project-wide train-ready sample collection, nnU-Net v2/custom TIF volume-segmentation backends, trained model library, prediction review import, and training-material capture for future local-axis automation.

Branch release notes are kept under `docs/releases/`. The full 1.2.0 TIF developer-preview release is documented in `docs/releases/1.2.0-tif-preview.md`.

TIF/CT is now integrated into the maintained branch, but it remains less broadly validated than the mature PDF and 2D/STL routes. Current TIF validation is mainly AntScan ant CT oriented. Do not claim broad cross-taxon TIF/CT validation unless new evidence is added.

## 2. Documentation Roles

- `README.md`: public GitHub landing page and installation entrypoint.
- `docs/releases/`: public release notes for shipped milestones.
- `TaxaMask使用手册.md`: researcher-facing Chinese operating manual.
- `LLM_CONTEXT_DETAILED.md`: current technical handoff for Agent/LLM/developer use.
- `docs/contracts/`: backend contracts that are safe to expose publicly.
- Detailed development changelogs, raw design drafts, execution checklists, test handoffs, and one-off validation logs stay in the local development repository and must not be assumed to exist in the public release tree.
- Internal design drafts, task handoffs, local agent sessions, local runtime configs, generated data, model weights, private projects, databases, and CT/TIF stacks must not be published.

Do not recreate older duplicate root context/readme files. Keep this file as the current technical handoff rather than a dated development log.

## 3. Safety Model

AI outputs are draft material until a researcher confirms them.

`manual_truth` is a protected storage role, not proof of who operated the confirmation control or of expert biological quality. Automated UI acceptance and agent adjudication must remain explicitly recorded as `agent_adjudicated` with `human_reviewed=false`; no machine execution path may be described as human or expert truth.

Labels restored from the legacy 2D label journal are also drafts. They use the distinct `legacy_journal_recovery` source, are excluded from AI one-click acceptance, and cannot enter training until the researcher explicitly confirms the recovered polygons through the maintenance recovery action.

Do not let automated tools overwrite:

- manual 2D polygons or confirmed masks
- confirmed VLM/SAM drafts
- `manual_truth` TIF label volumes
- source TIFF stacks
- part volumes, part masks, contours, or extraction metadata
- exported Local Axis reslices, unless the user explicitly performs a destructive delete

For TIF part labels, model predictions should land in `editable_ai_result` with a `raw_ai_prediction_backup`, not `manual_truth`.

For Local Axis automation, future model outputs should be proposals that require review. They should not directly create final reslice outputs without explicit researcher confirmation.

All maintained training entrypoints use verified researcher truth and a SQLite-backed run ledger. Unreviewed 2D drafts, TIF predictions, or Local Axis proposals cannot enter training. There is no separate formal/temporary training mode; editable run notes express purpose and importance without changing immutable configuration, split, hash, artifact, or status facts.

When a required source, reviewed label, configuration snapshot, or model weight is missing or has a different fingerprint, training stops. Recovery must recheck, relocate identical content, restore a verified copy, or register intentional changed content as a new version with a note. There is no bypass that silently accepts current bytes as the old version.

Managed Locator, Base SAM, SAM decoder, and Blink bundles are read once from a trusted root, checked by file identity, size, and SHA-256, and loaded from those verified bytes. Locator scope and output shape, SAM decoder/Base SAM pairing, and Blink parent/child/backend/schema identity remain binding through training, publication, cold loading, and cache reuse. Model or device changes are blocked while training, verification, loading, or project-bound inference is active.

The maintained 2D and Blink GUI paths perform both Registry verification and the final pre-training content recheck in a background worker. Progress includes current file, percentage, read rate, and ETA. Cancellation must prevent training startup and close any created active run as `cancelled`. Selected image-group runs bind and verify only their selected source/label UIDs plus shared schema, effective config, and selected starting weights. The first-pass capability is single-use and bound to the project, data version, run, revisions, and verification events. Before success and weight activation, the bound Registry inputs receive a completion recheck; persistent changes fail the run and leave pending weights inactive. This reduces but does not eliminate TOCTOU without immutable snapshots. Do not replace byte-level rechecks with size/mtime/inode caching unless a future snapshot mechanism provides equivalent guarantees.

Batch panel splitting prepares its source inventory without repeated per-image project lookups, then performs detection and JPEG encoding in a background worker. The user must confirm the pending source count before work starts. Progress, cancellation, per-image checkpoints, atomic temporary-file promotion, project-task guards, and rollback keep completed crops recoverable without registering partial JPEGs or writing results into a different project.

## 4. Launch And Runtime

Primary launch scripts:

- `启动TaxaMask.bat`
- `启动TaxaMask.sh`
- `tools/start_antsleap_high_performance_gpu.ps1`
- `启动AntCode修复面板.bat`
- `启动AntCode修复面板.sh`

The Windows launcher prefers a Conda environment named `taxamask`, then falls back to older `antsleap` environment names. If `TAXAMASK_PYTHON_EXE` is set, it wins.

This developer branch enables the TIF workflow by default through `TAXAMASK_ENABLE_TIF_WORKFLOW=1` in the launch scripts unless the user overrides it.

For TIF/CT GPU preview, the active Python executable should be assigned to the NVIDIA high-performance GPU in Windows Graphics settings or NVIDIA Control Panel. The app can help set OpenGL-related environment variables, but Windows hybrid-GPU routing ultimately depends on the selected `python.exe` path and driver policy.

The TIF workbench status text and renderer overlay should be used to confirm whether rendering is using NVIDIA, integrated graphics, or CPU fallback.

On Windows, embedded Qt WebEngine rendering defaults to `auto`, allowing available integrated graphics to handle browser composition instead of forcing all Agent UI work onto the CPU. `TAXAMASK_QTWEBENGINE_RENDERING=software` is the explicit compatibility fallback for broken drivers; Linux/WSL continue to default to software/external-browser-safe behavior. Before the embedded Agent panel opens, the TIF workbench cancels queued slice and 3D preview work so that large-volume CPU tasks do not continue competing with the conversation UI.

## 5. Agent Center

The embedded Agent Center uses the first-party `vendor/ant-code/` runtime.

The current embedded runtime is labeled `2.3.0-taxamask.1`. It selectively incorporates the Ant Code 2.3.0 Dashboard and shared runtime, including path-based image reading, attachment recovery, adaptive context compression, updated KaTeX and Mermaid, reconnection, turn checkpoints, tool activity, background handoffs, model configuration, and file classification. The chat shows deliverables and expandable process files. Quick mode is optional in the embed. The three annotation workbenches can stage a single image or a visible canvas preview in the composer. Plain Ask Agent remains text-only. Browser mode uses the system clipboard. Submitted attachments use the workspace ant-code-uploads/ directory. TaxaMask supplies the source-write guard, extra skill roots, Qt embed theme, and `src/cli/dashboard-embed.ts` launch. Scheduled tasks, standalone sidebars, and standalone source updating are outside the embedded workflow. The embedded version is independent of the TaxaMask version. The development checkout is the source tree Agent Center opens, regardless of its folder name. The runtime includes config-v2 and the git tool set under the TaxaMask source-write guard.

The embedded chat header exposes computer controls. Ctrl+Shift+F12 requests manual takeover while TaxaMask has focus. The native launch supplies TAXAMASK_HOST_PID so desktop observation can identify host windows. Browser downloads and saved screenshots go through the embedded write guard. Managed controls share the OS account queue at ~/.ant-code/control/queue.json. The queue carries coordination state only. Desktop drivers cover Windows and macOS, while browser automation uses a locally installed Chromium-based browser with playwright-core. The six execution and image switches live under network settings. Web tools support Crossref, ranked results, passage and PDF text-layer retrieval, and opt-in automatic rendering. MCP connections are reused by session.

Configuration precedence is TaxaMask-specific: bundled defaults < environment defaults < explicit `LAB_AGENT_CONFIG` < current project configuration. The Dashboard uses config-v2 settings documents. Do not restore automatic reads from the user's default `.ant-code` configuration directory.

Visible conversation history and model-resume context use separate transcript archives (`<session>.transcript/` and `<session>.model-context/`). Internal guide prompts must not appear as researcher-visible messages. The Dashboard must keep active background subagent and terminal state visible after the main answer ends, reconnect active sessions, and show the running send action as an interrupt action.

Ant-Code 1.3 Dashboard APIs are cookie-authenticated. TaxaMask startup health polling and preflight must first GET `/` to receive the port-scoped session and CSRF cookies, then reuse that cookie session for `/api/status`, `/api/trust`, `/api/sessions`, and `/api/shutdown`; mutation requests must also send `x-antcode-csrf-token`. Direct unauthenticated API calls fail with HTTP 401 by design.

The standalone Dashboard keeps its responsive sessions/conversation/files navigation, but `taxamask_embed` must hide that navigation because the embedded workspace intentionally omits the standalone sidebars. Qt theme injection must cover both light and dark states for long-transcript controls, connection status, permission/full-access confirmation, question review, queue/background status, shutdown, and model configuration. Do not rely on standalone dark fixed colors inside the light TaxaMask theme.

The post-load localization adapter must be idempotent. A translation helper may normalize text for matching, but it must not write a value back when the visible text is semantically unchanged. Direct text nodes with layout whitespace must preserve that whitespace without inserting the raw value into itself, and every `textContent` write observed by the body-wide `MutationObserver` must be guarded by an exact value comparison. The five model-configuration toggle labels are the regression fixture: repeated Chinese passes must perform zero writes, while an English translation may write once and must then remain stable.

Important files:

- `AntSleap/ui/taxamask_agent_panel.py`
- `AntSleap/core/agent_context_routes.py`
- `vendor/ant-code/`
- `skills/EMBEDDED_SKILLS.json`

The embedded registry automatically exposes 14 maintained Skills: 10 general Agent Center Skills, `taxamask-pdf-evidence`, `taxonomy-paper-finder`, the Chinese-first `paper-distill` variant, and the Windows-oriented `unsloth-studio-finetune` variant. Paper Distill and Unsloth remain independently adapted TaxaMask variants rather than byte-for-byte mirrors of their standalone repositories. Keep their source commit, local version, license, sync policy, and test command current in `skills/EMBEDDED_SKILLS.json`.

The embedded Node gate must run `npm run verify:release` and `npm test`; a zero-test result is not acceptable. CI also runs the Paper Distill bundle tests separately. Every `allowed-tools` entry declared by a bundled Skill must exist in `BUILT_IN_TOOLS`, and the registry test must fail when a Skill references an unavailable tool.

Gateway credentials are scoped to their endpoint/profile. Changing a gateway URL or protocol without explicitly providing that profile's key must clear the inherited key rather than send it to another service. Custom profile IDs are preserved, duplicate endpoint profiles are folded for persistence, obsolete health-check hosts are removed, deleting the active/final gateway leaves an explicit empty state instead of falling back to an old profile, and configured context limits are capped by the selected model's declared window.

Normal Ask Agent behavior sends compact workbench context, not full private project data. It should include diagnostic route, focused source references, artifact hints, and safety notes.

If the GUI cannot start, use the recovery dashboard script. It avoids importing the PySide6 GUI and starts the browser-based Ant-Code dashboard.

For long-running terminal jobs started by Agent Center, prefer registered background terminal tasks. Use `background_shell` for long commands, `background_terminal_list` before restarting servers/viewers/downloads/renders/training jobs, and `background_terminal_cancel` to clean up stale registered terminal tasks. This keeps PDF extraction, candidate import, preview generation, backend services, and training commands visible and cancellable from the Agent Center path.

Do not send API keys, private gateway URLs, large project JSON, database contents, TIF sidecars, or full local logs into prompts unless the user explicitly approves a specific diagnostic extraction.

## 6. 2D/STL Route

Main source areas:

- `AntSleap/main.py` (startup and compatibility facade only)
- `AntSleap/ui/main_window_shell.py`
- `AntSleap/ui/main_window_project_lifecycle.py`
- `AntSleap/ui/main_window_image_navigation.py`
- `AntSleap/ui/main_window_image_grouping.py`
- `AntSleap/ui/main_window_part_tree.py`
- `AntSleap/ui/main_window_annotation.py`
- `AntSleap/ui/main_window_blink_context.py`
- `AntSleap/ui/main_window_blink_workflow.py`
- `AntSleap/ui/main_window_model_management.py`
- `AntSleap/ui/main_window_training.py`
- `AntSleap/ui/main_window_prediction.py`
- `AntSleap/ui/main_window_vlm.py`
- `AntSleap/ui/main_window_export.py`
- `AntSleap/ui/main_window_presentation.py`
- `AntSleap/core/project.py`
- `AntSleap/ui/canvas.py`
- `AntSleap/core/vlm_preannotation.py`
- `AntSleap/core/sam_helper.py`
- `AntSleap/core/model_profiles.py`
- `AntSleap/core/external_backend.py`
- `AntSleap/core/external_blink_backend.py`
- `AntSleap/core/cascade_routes.py`
- `AntSleap/ui/blink_lab.py`

Current researcher-facing route:

1. Open or create a 2D/STL project.
2. Import specimen images, PDF-derived candidates, or STL-rendered 2D views.
3. Use VLM boxes and SAM masks only as drafts.
4. Confirm formal annotations manually.
5. Use Child Expert Session / Blink for parent-context child-part refinement.
6. Train or route internal/external models.
7. Export reviewed datasets.

Storage state:

- New 2D projects are SQLite-backed by default.
- The project entry file is `*.sqlite_manifest.json`; it points to the adjacent `*.taxamask.sqlite` database.
- Opening an old 2D JSON project prompts for migration to SQLite, creates a migration report and legacy JSON backup, then opens the manifest.
- Opening the same old JSON again should reuse the existing migrated manifest instead of rerunning migration.
- If a user accidentally selects the SQLite database file itself, the GUI tries to locate the matching manifest and opens that entry file.
- Project SQLite is also authoritative for integrity versions, training runs, effective configurations, actual train/validation assignments, artifacts, terminal status, recovery state, and run-note links. JSON reports and manifests remain atomic readable artifacts or projections, not a second project-state backend.
- Supported 2D and TIF schema upgrades create a verified database backup, hold one writer transaction through migration and validation, and commit only after integrity checks pass. Failed upgrades roll back the complete transaction. TIF v1 upgrades explicitly to v2; code must reject a newer unknown schema instead of rewriting its version.
- Multi-image auto-annotation, external-image registration, project save, and SQLite integrity checks commit as one project transaction. A failed application or save restores memory and durable state while preserving dirty data for retry. Legacy JSON journal publication uses an advisory lock, `fsync`, staged SHA-256 verification, and atomic replacement; journal-only failure is an explicit partial success, not a complete annotation success.

Important semantics:

- STL is handled as rendered 2D review images, not direct mesh painting.
- VLM boxes are low-priority drafts.
- Model predictions may replace unconfirmed AI drafts, but not manual or confirmed labels.
- Child Expert Session is the user-facing wording. `Blink` remains in code for historical compatibility.
- Large projects should avoid eager first-image loading, unnecessary model warmup, and repeated full-tree refreshes.

Current fourth-round MainWindow architecture state (accepted candidate 2026-07-12, with recorded manual coverage gaps):

- `AntSleap/main.py` is 763 physical lines. `MainWindow` has a 36-line class body, one 13-line constructor, no direct writable state assignments, and no direct Qt connections.
- Workflow behavior is owned by focused mixins listed above. `main.py` keeps historical class/function re-exports for compatibility; do not move workflow implementations back into the facade.
- The architecture audit scans 30 responsibility modules and records 194 real `connect/connect_once` bindings. The public MainWindow class itself owns zero direct bindings.
- PDF and TIF workbenches are created on first entry. Re-selecting the same 2D image reuses the loaded pixmap; file-list updates use local row/status updates where possible.
- Image import, SAM prompts, parent/child training, batch prediction, VLM, and dataset export are project-bound tasks. Normal project switching is blocked while they run, and callbacks verify the originating ProjectManager/path before applying or saving results.
- Blink child-training callbacks are bound to the concrete worker and its startup project path. A stale worker may leave its model file as an auditable artifact, but it must not register, appoint, or enable a route in the current project.
- `active_project_kind` is the visible shell mode. `last_workbench_kind` remembers the most recent `image` or `tif` workbench while Start Center/Agent is visible, so recent-project and shutdown routing must not infer project type from the `start` page alone.
- VLM callbacks also verify worker run ID. Stale run/project results must not write the current SQLite project; they may retain an independent artifacts summary for audit.
- `predict_full_pipeline` is split into testable input, Locator, crop, expert-route, SAM, and assembly stages without changing its public result contract. Stage decisions and timing are emitted through the existing `TaxaMask_outputs/runtime_logs/` logger; detailed diagnostics remain opt-in and must not include source images, full masks, large arrays, credentials, or private absolute paths.
- AI drafts, confirmed labels, manual truth, PDF candidates, STL-rendered evidence, Blink trajectories, and TIF label roles remain distinct.
- Direct private implementation references to methods defined in MainWindow dropped from 146 to zero. GUI contract tests still call inherited workflow methods through a real window and are tracked separately.
- Researcher acceptance covered the primary interactions and found no current issue, including the representative TIF/3D/label-schema/Local-Axis/large-reslice paths. This was not a complete manual pass over every TaxaMask feature; unchecked 2D/Blink/VLM/PDF/export items remain an explicit residual manual-coverage list rather than claimed passes.

## 7. PDF Evidence Route

Main source areas:

- `AntSleap/ui/pdf_processing_widget.py`
- `core/pdf_processor/`
- `tools/agentic/`
- `screener_configs/`
- `part_description_configs/`
- `vendor/ant-code/config/skills/taxonomy-paper-finder/`

PDF processing creates evidence, candidates, captions, figure clips, and provenance. It does not create training truth automatically.

Each PDF extraction uses its exact source identity and a run-scoped namespace. Database extraction commits before import-ready publication, while the projection itself uses staging, publish, and rollback. A projection failure after database commit is `partial_success`; it must preserve the last valid projection and its referenced images. Resume-only projection repair is allowed only while all committed source images still exist, otherwise the PDF is fully re-extracted.

Expected Agent behavior:

- Work one stage at a time: stage 0 literature/PDF source readiness and discovery mode, key/model readiness, screening criteria, figure-review criteria, then run/result diagnosis.
- At stage 0, first ask whether the researcher already has a PDF folder. If not, use `vendor/ant-code/config/skills/taxonomy-paper-finder/SKILL.md` for daily monitoring, focused topic search, selected-paper acquisition, or lawful batch harvest before screening.
- Discovery is metadata-first and must not automatically download all candidates. Ask before downloading; the bridge from a reviewed screening report defaults to the `deep-reads` selection.
- The embedded runtime defaults to `TaxaMask_outputs/taxonomy-paper-finder/`, outside vendored source and ignored by Git. Do not redirect runtime reports, manifests, or PDFs into tracked Skill directories.
- Stage 0 outputs may include normalized paper records, a screening report, JSON/Markdown/HTML digests, `records.csv`, `doi_list.txt`, `summary.json`, `download_manifest.csv`, and `pdfs/`. Treat decisions, `download_manifest.csv`, and metadata records as source/provenance audit artifacts.
- Harvest boundaries: use only open metadata and legally exposed PDF links. Do not use Sci-Hub, LibGen, paywall bypasses, CAPTCHA bypasses, or logged-in website scraping.
- Keep provenance visible: PDF path, page, caption, nearby text, profile, and extraction status.
- Do not merge PDF output into labels without researcher review.

## 8. TIF/CT Project Model

Main source areas:

- `AntSleap/core/tif_project.py`
- `AntSleap/core/tif_volume_io.py`
- `AntSleap/core/tif_backend.py`
- `AntSleap/core/tif_storage.py`
- `AntSleap/core/tif_materialization_cache.py`
- `AntSleap/core/tif_storage_inventory.py`
- `AntSleap/core/tif_storage_lifecycle.py`
- `AntSleap/core/tif_storage_migration.py`
- `AntSleap/ui/tif_workbench.py`
- `docs/contracts/ant3d_tif_backend_contract_v1.md`
- `docs/contracts/tif_local_axis_backend_contract_v1.md`

The TIF project is independent from the 2D/STL project model.

Storage state:

- New TIF projects are SQLite-backed by default.
- The TIF project entry file is `*.tif_sqlite_manifest.json`; it points to the adjacent `*.taxamask_tif.sqlite` database.
- Old TIF JSON projects can migrate to SQLite with a progress dialog.
- TIF SQLite schema v3 adds registered asset identities, run-to-asset references, materialization records, retention pins, cleanup plans/items/events, and cleanup lifecycle audit state. Older supported schemas migrate transactionally; newer unknown schemas remain fail-closed.
- TIF sidecar volumes, labels, part volumes, masks, contours, and reslice outputs remain in normal project folders. The database stores project index records, paths, metadata, review state, and provenance.
- `working_edit`, `manual_truth`, part/reslice truth, and model-draft paths are compared by physical platform identity and must not alias or overlap as ancestor/descendant directories. Volume replacement, in-memory lineage updates, and SQLite save form one coordinated transaction; failures restore all three layers. A committed replacement is not rolled back merely because an obsolete backup cannot be deleted; the bounded project maintenance sidecar records that cleanup warning.
- If a user accidentally selects the TIF SQLite database file itself, the GUI tries to locate and open the matching manifest.

Core records:

- specimen records
- sidecar volume paths
- material maps
- label schemas for part/reslice segmentation training
- label roles: `working_edit`, `manual_truth`, `editable_ai_result`, `raw_ai_prediction_backup`; legacy full-specimen model drafts may still appear as `model_draft`
- part records
- part ROI records
- part masks and contours
- extraction metadata
- Local Axis reslice records
- TIF segmentation model library records
- integrity versions and training-run ledgers
- mesh export runs, items, and later verification reviews

Legacy TIF project JSON is now a migration source rather than the preferred active project store. Large volumes live in project sidecar directories.

TIF storage authority and cleanup policy:

- L0 contains source volumes, reviewed truth, and unknown/unregistered files; L1 contains active project working/training data. Both levels are protected from automatic cleanup.
- L2 contains registered reproducible materializations, preview caches, and staging data; L3 identifies transaction-temporary or partial-download data. Being L2/L3 only means the item may be considered after safety checks, not that it can be deleted immediately.
- Current cleanup plans include only registered, verified L2 reproducible caches, or legacy caches that an explicit migration scan proved reproducible and hash-verified. Unknown historical files remain L0-protected.
- Compact-label migration is an explicit maintenance action, not a startup rewrite. It verifies the label-ID range, shape, values, and project state before replacing an old wider label sidecar.
- The lifecycle is dry-run plan -> recoverable quarantine -> optional restore -> irreversible purge after a grace period. Purge requires the exact plan ID. An explicit grace-period override is additionally required for early purge and records `grace_period_overridden`.
- The workbench exposes analysis, plan generation, embedded-Agent handoff, and report opening. The Agent may explain and recommend from compact reports, but moving or deleting data requires explicit researcher authorization.

Plain TIFF stack import creates an image volume but not trusted training truth. AMIRA-style imports can provide label volumes, but label shape/material consistency must be checked before treating a specimen as train-ready.

Physical scale is trusted only when the actual volume metadata and the project SQLite record both set `scale_verified: true` and their normalized `spacing_unit` and `spacing_zyx` values match. Missing, legacy, or conflicting evidence keeps the numeric voxel spacing for array operations but sets the unit to `unknown` and derived geometry to `unitless`. NIfTI/NRRD/MHA/OME-TIFF exchange, nnU-Net/MONAI, TIF-Blink, Local Axis, prediction import, and STL export must preserve this downgrade and must never infer millimeters from positive spacing or a historical default.

Current TIF volume-segmentation training semantics:

- A label schema defines numeric label meaning. It is not a training sample by itself.
- For `prepare_dataset` and `train`, the workbench first collects all project-wide train-ready part/reslice samples that have reviewed `manual_truth`, matching image/label shape, a bound nonempty label schema, valid label IDs, and verified train-ready status.
- If there are no train-ready part/reslice samples, it falls back to train-ready top-level specimen volumes.
- `prepare_dataset` can run with one exported sample for layout inspection. The bundled real nnU-Net v2 train adapter requires at least two exported training samples before calling nnU-Net.
- Label sidecars select the smallest unsigned dtype that can represent the active label-ID range. Values are checked before assignment/export so a compact dtype cannot silently wrap a material ID.
- The bundled nnU-Net v2 adapter uses `materialization_policy=backend_owned` and creates only its required NIfTI inputs on demand. Content-addressed cache keys include verified source identities and effective export settings; verified repeats can reuse cache content or a hard link. Generic third-party backends retain `generic_preexport` compatibility and declare `required_formats`.
- Every backend contract includes an input-asset identity summary and conservative disk peak preflight. Insufficient space stops the run before the external process starts. Training still creates required backend worksets and model outputs; do not describe the architecture as zero-copy or zero-duplication.
- Prediction import writes a review layer plus `raw_ai_prediction_backup`. For part/reslice targets the review layer is `editable_ai_result`; for top-level specimen targets it is pending-review `working_edit` plus a legacy `model_draft` audit record. It must never auto-overwrite `manual_truth`.
- Successful train runs register a TIF segmentation model record in the project model library. The record stores model manifest, run/result paths, trained samples, label schema IDs, notes, and usability metadata. Deleting a model-library record removes only the registration, not weights or run artifacts.

TIF has two different external-backend concepts:

- Volume segmentation backend: `AntSleap/core/tif_backend.py` and `docs/contracts/ant3d_tif_backend_contract_v1.md`. It prepares train-ready part/reslice or top-level `manual_truth` data, runs editable prepare/train/predict commands, imports part/reslice predictions as `editable_ai_result` plus `raw_ai_prediction_backup`, and imports top-level predictions as pending-review `working_edit` plus `raw_ai_prediction_backup` and a legacy `model_draft` audit record.
- Default TIF volume backend preset: `taxamask_tif_nnunet_v2_backend`, implemented by `AntSleap/tools/tif_nnunet_v2_backend.py`. It exports nnU-Net v2 `.nii.gz` raw datasets, calls `nnUNetv2_plan_and_preprocess`, `nnUNetv2_train`, and `nnUNetv2_predict`, writes a TaxaMask model manifest, and remaps compact nnU-Net labels back to the project label-schema IDs before import.
- The TIF backend contract is backend-neutral. Users or Agent tasks may replace the editable command fields with MONAI, a custom 3D U-Net, or another backend if it reads `ant3d_tif_backend_contract_v1` and writes `ant3d_tif_backend_result_v1`.
- Local Axis proposal backend: `AntSleap/core/tif_local_axis_ai.py` and `docs/contracts/tif_local_axis_backend_contract_v1.md`. It proposes global ROI or local-frame candidates for review. It must not directly create final reslice TIFFs or write `manual_truth`.

## 9. TIF Workbench

Main file:

- `AntSleap/ui/tif_workbench.py`

The TIF workbench supports:

- opening/importing TIF projects
- specimen tree navigation
- slice review across Z/Y/X axes
- material map inspection/editing with visible swatches and color picker support
- explicit annotation tools: brush, eraser, picker, and pan
- label-schema creation/import/export/binding before label selection
- annotation cursor radius preview for brush/eraser/picker
- save-status feedback for dirty working-edit slices
- editable AI result review, raw prediction backup display, and acceptance to `manual_truth`
- undo/redo and annotation shortcuts
- ROI and key-slice contour workflow
- part volume creation
- mask preview and accepted part mask writing
- GPU/CPU volume preview
- full volume and part volume view modes
- Local Axis Reslice in the right-side work area
- training-material manifest export for Local Axis data capture
- TIF backend prepare/train/predict controls
- storage occupancy analysis, auto-rescanning cleanup-plan generation, embedded-Agent handoff, and latest-report opening
- train-ready sample diagnostics and top-level fallback
- trained model library selection, notes, model-manifest handoff, and registration-only deletion
- reviewed-label STL export with separate raw measurement and optional smoothed preview artifacts
- SQLite-backed mesh export history, verification, retry, interrupted-run recovery, and explicit safe cleanup
- explainable high-risk ordering in the existing Local Axis proposal queue, with original and confidence ordering retained

Current TIF workbench architecture notes:

Current third-round TIF architecture state (accepted 2026-07-10):

- `AntSleap/ui/tif_workbench.py` is 5,041 physical lines, with 219 Widget methods and 11 direct `.connect(...)` calls. The release baseline was 14,234 lines.
- Full workflow owners now live in `tif_selection_workflow_controller.py`, `tif_project_lifecycle_controller.py`, `tif_annotation_workflow_controller.py`, `tif_roi_workflow_controller.py`, `tif_part_mask_workflow_controller.py`, `tif_volume_render_controller.py`, `tif_local_axis_controller.py`, `tif_backend_panel_controller.py`, and `tif_result_review_controller.py`.
- `tif_workbench_view_builder.py`, `tif_workbench_view.py`, `tif_workbench_signal_router.py`, `tif_workbench_coordinator.py`, and `tif_workbench_shell.py` own widget construction, view access, signal contracts, cross-workflow locks/order, and shell lifecycle. Do not move these responsibilities back into the public Widget.
- Display mode changes must go through `TifWorkbenchWidget.on_display_mode_changed(...)`; direct writes can desynchronize the combo, internal state, stacked canvas, controls, and render request.
- GPU canvas signals `render_failed`, `render_info_changed`, and `render_stats_changed` must connect directly to `TifVolumeRenderController`. The corresponding Widget wrappers were intentionally removed; do not reconnect signals to `TifWorkbenchWidget` or recreate pass-through methods.
- GPU canvas mouse interactions also call `TifVolumeRenderController` directly: rotate, pan, interaction-finish scheduling, and wheel zoom. Both offscreen QLabel and embedded QOpenGLWidget paths must follow this rule; Local Axis endpoint interactions remain owned by `TifLocalAxisController`.
- Selection loading must avoid duplicate work on the GUI thread: load the editable mapping before the visible label layer, reuse that same copy-on-write mapping when the selected role is `working_edit`/`editable_ai_result`, suppress intermediate slice rendering, and render once after all selection state is ready. Shared mappings must be released once by object identity.
- While specimen/part/reslice selection is loading, every volume-render request must be coalesced rather than executed. After selection state is complete, schedule exactly one render on the next Qt event so large reslices use the existing background preview builder instead of synchronously downsampling on the GUI thread.
- Large saved reslices must enter the background preview-build route before GPU upload. Do not restore the old synchronous `build_volume_texture_from_source` exception for reslices: a real 765 x 1577 x 1428 GAGA reslice made selection appear unresponsive. Full-volume GPU policy remains separate.
- Large full volumes now follow the same background-first preview rule. For full-volume sources of at least 512 MiB, the initial overview is capped at maximum dimension 512 on OpenGL renderers or 128 on the CPU fallback. ROI/detail preview requests remain separate and may use higher local resolution. Do not restore synchronous full-volume texture construction on the GUI thread, including for integrated-GPU/OpenGL systems.
- Z/Y/X slice extraction, percentile normalization, and label compositing move to `TifSliceRenderWorker` when the source is at least 32 MiB. Repeated navigation cancels the old worker result and coalesces to the latest requested slice. Project/specimen release must wait for both slice and 3D preview workers before closing memory maps.
- A completed import lands on Z-axis slice review even if the workbench was previously in 3D mode. This prevents an automatic full-volume render from immediately following a long import; the researcher can enter 3D explicitly after the first slice is available.
- TIF working volumes are built under `image.ome.zarr.building`, flushed and closed, then atomically promoted to `image.ome.zarr`. A stale `.building` directory is removed before retry and a failed build cleans its partial directory. Import progress must remain below 100 until working-volume finalization and project persistence both succeed; only the worker completion event emits 100.
- Import/materialization progress dialogs deliberately have no close button. This does not claim mid-write cancellation support: it prevents a hidden dialog from implying that disk work stopped while preserving rollback guarantees.
- Selection-triggered image/label memmaps are detached immediately but closed in a background release thread. The release waits for any previous preview-build thread before closing mappings, so responsiveness must not introduce use-after-close races. CPU background preview loops may yield to the UI, but their numerical output must remain identical.
- Part-mask auto-fill controllers are Qt `QObject` instances, while preview `QThread` objects use the workbench as their parent. Do not pass a plain Python controller as a Qt parent. Auto-fill rasterizes only the combined keyframe-polygon bounding region, caches signed-distance fields per keyframe, and checks cancellation throughout; the output must remain pixel-identical to the established Matplotlib polygon-boundary semantics.
- Slice rendering, part-mask auto-fill, and volume-preview preparation start at low thread priority. Repeated slice/volume requests keep only the latest request even while an old Qt thread is finishing, and entering Agent Center cancels outstanding slice/volume preview computation first.
- CPU volume projection is bounded to 250,000 sampled points. This is a display-time responsiveness limit only and must not downsample source volumes, label volumes, saved masks, extracted parts, or training data.
- When entering a part or reslice, label-schema UI restoration must prioritize the persisted `part.training.label_schema_id` over the combo box's previous browsing selection. Binding was already persisted; the accepted follow-up fix corrected only restoration priority.
- Selection loading completion is explicit. A completed part/specimen selection must not leave the operation status saying that loading is still in progress.
- The visible acceptance machine currently requires the supported CPU 3D fallback because Qt/OpenGL renderer initialization is unstable. Treat this as renderer/driver compatibility, not TIF corruption. CPU fallback was accepted for this round; embedded/offscreen GPU paths remain covered by contracts and tests.
- Top-level prediction results are `working_edit/pending_review` plus `raw_ai_prediction_backup/raw_backup` and model draft. SQLite migration must preserve all three roles. Never auto-promote a reviewed-looking prediction into `manual_truth`.
- Train-readiness diagnostics must not report image/label shape mismatch when manual truth is absent. Report shape mismatch only when both records exist.
- Real acceptance evidence used an isolated 294×294×284 ant head and a Dataset601 647×647×195 ant-brain volume. The researcher accepted the Local Axis anatomy and considered the Dataset601 brain-region boundaries reasonable. This is an ant-domain validation, not a cross-taxon claim.
- Final post-acceptance validation after Agent-context alignment: 778 tests across 11 suites, with one environment-dependent skip; changed/new Python files compile and `git diff --check` passes.
- The current controllers are workflow owners but are not fully decoupled ports: most still hold the complete Widget, production lifecycle-hook subscriptions remain incomplete, `TifVolumeRenderController` and `TifPartMaskWorkflowController` exceed the suggested 1,500-line review threshold, and 140 tests still reference private implementations. Do not claim complete controller isolation.
- The public third/fourth-round architecture record is consolidated in `docs/architecture/taxamask_refactor_round3_round4_summary_zh.md`. Raw Stage reviews, method/signal ledgers, and one-off acceptance cards are historical Git evidence, not current public-tree guidance.

- `AntSleap/ui/tif_workbench.py` remains the public PySide workbench entry, but new business rules should preferentially go into `AntSleap/core`, `AntSleap/services`, or the TIF task layer.
- TIF workbench helper modules now hold canvas/widgets, dialogs, translations, workers, layout/page builders, control panels, styling, Agent context assembly, and extracted helper functions.
- Core guards define label write safety, prediction import policy, truth promotion policy, and source/target write intent checks.
- Service/controller modules cover selection state, label edit requests, truth promotion, ROI part requests, backend workflow selection, preview/resource failure classification, volume preview requests, training/prediction panel state, and Local Axis draft/frame/reslice payloads.
- `AntSleap/core/tif_task_context.py`, `AntSleap/core/tif_task_state.py`, `AntSleap/services/tif_task_manager.py`, and `AntSleap/ui/tif_tasks.py` provide the unified task lifecycle. TIF import, Amira import, materialize, label save, truth promotion, ROI creation, backend train/predict, Local Axis export, volume preview, and mask preview are tracked with task context/state.
- `get_agent_context()` exposes `tif_task_summary` and `tif_state_summary`; use these before guessing whether the user is blocked by saving, training, prediction, import, preview, or Local Axis export.
- TIF architecture regression groups are defined in `tests/tif_architecture_test_groups.py`.
- Earlier TIF architecture decisions are summarized in `docs/architecture/tif_workbench_refactor_plan_zh.md` and `docs/validation/tif_architecture_refactor_validation_zh.md`; raw stage notes remain available only through Git history.

The TIF workbench should remain a specialized TIF route. Do not force its controls into the 2D/STL main labeling workflow.

## 10. Part ROI And Part Volume Extraction

Main files:

- `AntSleap/core/tif_part_extraction.py`
- `AntSleap/core/tif_project.py`
- `AntSleap/ui/tif_workbench.py`

Important functions:

- `crop_volume_to_part(...)`
- `add_rectangular_keyframe(...)`
- `add_polygon_keyframe(...)`
- `interpolate_masks_from_keyframes(...)`
- `build_preview_mask_from_contours(...)`
- `write_part_mask(...)`

The intended workflow is:

1. Use full volume / slices / 3D preview to locate a target part.
2. Draw ROI and key-slice contours.
3. Preview interpolated mask.
4. Accept part mask.
5. Crop part volume.
6. Work on the part volume rather than reslicing the full source TIFF.

Part outputs live under the selected specimen and part. The source TIFF stack must stay unchanged.

## 11. GPU Volume Preview

Main file:

- `AntSleap/ui/tif_gpu_volume_canvas.py`

Important class:

- `TifGpuVolumeOffscreenWidget`

Important methods:

- `set_volume_data(...)`
- `set_mask_data(...)`
- `set_render_state(...)`
- `volume_shape_scale(...)`

Current preview behavior:

- Offscreen GPU rendering is the preferred path to reduce conflicts between Qt WebEngine / Ant-Code and OpenGL canvas composition.
- CPU fallback exists for unsupported or failed GPU rendering, but it is not the target for heavy CT inspection.
- The renderer supports volume tint/transfer settings, mask boundary display, masked image display, zoom, pan, view rotation, near/front clipping, observation-side clip plane, and local-axis overlays.
- The clip-plane section is display-only. It should not mutate source data, labels, part volumes, masks, or reslice outputs.
- Section rendering is intentionally texture-like and integrated with the current volume tint, because the user needs fine local structure inspection without a detached CT-slice panel feel.
- Missing shader uniforms can trigger GPU fallback. If a visual change adds shader parameters, update both offscreen and embedded GPU paths and add tests.

Performance expectations:

- Dynamic slider/drag interactions should use lighter rendering when possible.
- Static inspection can use higher-quality display, but it should not over-smooth local structures until they look blurrier than the moving preview.
- Zoom should preserve as much local detail as the loaded preview texture allows. It cannot recover detail removed by prior downsampling.

## 12. Local Axis Reslice

Main files:

- `AntSleap/core/tif_local_axis_reslice.py`
- `AntSleap/core/tif_local_axis_ai.py`
- `AntSleap/core/tif_local_axis_batch.py`
- `AntSleap/core/tif_local_axis_signal.py`
- `AntSleap/ui/tif_workbench.py`
- `docs/contracts/tif_local_axis_backend_contract_v1.md`

Local Axis Reslice is a generic part-volume workflow. It is not Brain Reslice. The first practical template is head/brain-oriented, but module names and data fields must stay generic.

Current researcher workflow:

1. Create and select a part volume.
2. Switch to part 3D preview.
3. Show source/output axes.
4. Copy locked source Z axis into an editable output Z axis draft.
5. Drag output-axis endpoints or drag the axis body inside the 3D preview.
6. Enable observation-side clip plane.
7. Pick roll reference A/B on the clip plane.
8. Check right-side summary and optional axis details.
9. Export confirmed reslice.
10. Select `part -> Reslices -> reslice item` to review the exported reslice image.

Critical semantics:

- Source Z axis is a locked reference showing original TIFF slice direction.
- Editable output Z axis is the actual reslice advance axis.
- Roll reference point pair is for in-plane direction standardization and review. It is not a second slicing axis.
- Reslice direction is strictly based on the editable output Z axis.
- Grayscale image reslicing uses linear interpolation.
- Mask/label reslicing uses nearest-neighbor interpolation.
- Export writes a new reslice item. It must not delete or overwrite source TIFF, original part volume, part mask, contours, or extraction metadata.
- High-risk ordering is a review priority, not a calibrated error probability. It uses status, hard flag, missing landmarks, confidence uncertainty, and active-model-version mismatch, and stores the rule version and component reasons.
- Sorting never accepts a proposal. Only the explicitly selected Local Axis proposal can be accepted, batch export reads accepted proposals only, and Local Axis acceptance itself does not create segmentation `manual_truth`.

Reviewed TIF labels can be exported as Blender 5.0-compatible STL through `AntSleap/core/mesh_export.py` and `AntSleap/ui/tif_mesh_export_dialog.py`. Export rechecks the current data-version/revision `manual_truth`. Trusted finite positive physical spacing is converted from ZYX to an XYZ millimeter measurement mesh; unknown units retain their numeric scale and become explicitly named `unitless` observation meshes. Smoothed copies are display-only and never measurement artifacts. Raw components are preserved without smoothing/hole filling/removal. Project SQLite is the only authoritative export ledger; default mesh export does not create a JSON sidecar. A run is complete only after source and every published STL hash verify. Interrupted or mismatched runs remain incomplete and expose verify, retry, and explicit record-scoped cleanup paths. Source and export paths are checked component-by-component and reject junctions, symlinks, and other reparse points.

Reslice outputs:

- `specimens/<specimen_id>/parts/<part_id>/reslices/<reslice_id>/image.tif`
- `specimens/<specimen_id>/parts/<part_id>/reslices/<reslice_id>/metadata.json`
- optional `mask.tif`
- project record in `part.metadata.local_axis_reslices[]`

The left tree structure is:

```text
specimen
  part
    Reslices
      reslice item
```

Selecting a part loads the original part volume. Selecting a reslice item loads the exported `image.tif` and optional `mask.tif`.

## 13. Local Axis Training Material Capture

Current TIF/CT Local Axis automation stance:

- Data capture is in scope.
- Fully integrated Local Axis training/inference is not yet the daily UI workflow.
- Backend scaffolding and contracts may exist for Local Axis proposals, but researcher-facing operation should remain review-first.

Each exported Local Axis reslice should record a `training_sample` both in `metadata.json` and in the project reslice record.

The sample should include:

- specimen and part identifiers
- template identifier when relevant
- source part image path, shape, and spacing
- mask availability
- parent bounding box or part extraction context
- locked source axis
- initial editable axis
- final editable axis
- origin
- roll reference point pair
- local frame
- reslice parameters
- output paths
- human confirmation flags
- `usable_for_training`
- operator notes
- timestamps
- software version
- provenance

`export_local_axis_training_manifest(...)` should prefer saved `training_sample` records instead of reconstructing loose fields. This keeps future AI training data auditable.

Future Local Axis training/inference should follow the 2D external-backend style:

1. TaxaMask exports a contract and dataset manifest.
2. External backend trains or predicts.
3. Backend outputs proposals.
4. Researcher reviews proposals.
5. Only accepted proposals can drive formal output.

## 14. Local Axis Signals And QC

Main file:

- `AntSleap/core/tif_local_axis_signal.py`

Body signal and QC plots are auxiliary only.

Reasoning:

- AntScan specimens vary in posture, container shape, and source slice direction.
- Small individuals may be scanned roughly head-to-tail or tail-to-head in tubes.
- Larger individuals may be oriented irregularly in box-like containers.
- Some larger individuals are cut transversely or obliquely so head, thorax, and abdomen may appear together.
- Therefore body signal should not be treated as the primary anatomical localization algorithm.

Allowed uses:

- navigation hints
- anomaly detection
- sample quality checks
- rough source-Z signal interpretation

Avoid showing heavy QC panels by default in the main TIF workbench.

## 15. External Backend Contracts

2D/STL contracts:

- `docs/contracts/external_backend_contract_v1.md`
- `docs/contracts/external_blink_backend_contract_v1.md`

TIF contracts:

- `docs/contracts/ant3d_tif_backend_contract_v1.md`
- `docs/contracts/tif_local_axis_backend_contract_v1.md`

The first contract is for TIF volume segmentation, project-wide train-ready part/reslice or top-level sample export, model-manifest production, model-library registration, and review-layer prediction import with raw prediction backup. The second contract is for Local Axis ROI/frame proposals. Do not route nnU-Net/MONAI-style label-volume prediction tasks to the Local Axis contract.

Contract rules:

- Commands should receive paths to contract JSON, not private data pasted into prompts.
- Backend result JSON must declare schema/version/status.
- Model outputs should be drafts/proposals.
- Importers should validate shape, material ID, schema version, and provenance.
- External backend failures should be recorded without corrupting project state.
- The bundled nnU-Net v2 adapter requires at least two samples for real training; one-sample `prepare_dataset` is useful for export inspection only.

## 16. Ask Agent Routing

Main file:

- `AntSleap/core/agent_context_routes.py`

Expected route keys:

- `general_settings`
- `stl_model_settings`
- `tif_model_settings`
- `labeling`
- `blink`
- `tif_volume`
- `pdf_evidence`

Route hints should point to current sections in this file, source files, and public contracts. Do not point Agent prompts at obsolete changelog headings.

Ask Agent context should stay compact. It should help the agent know what to inspect, not dump project files or private data.

For `labeling`, source hints must point to `main_window_agent_context.py`, `main_window_annotation.py`, `main_window_blink_context.py`, and `main_window_vlm.py`, not to removed implementations in `AntSleap/main.py`. The first project artifacts are the 2D SQLite manifest/database, active image, annotation provenance, route records, project task context, and recent log excerpt.

For `tif_volume`, the context should expose label schema ID, train-ready part/reslice count, train-ready top-level count, selected training scope, selected/registered model-library state, backend command presence, active backend action, run folder, result JSON, recent log excerpt, selection-loading state, background preview state, pending post-selection render state, deferred volume-array release state, and compact references to the latest storage inventory/cleanup reports. This lets the Agent distinguish a blocked selection callback from normal background preview preparation or old-memory release, explain whether the user is blocked by missing labels, missing review acceptance, missing nnU-Net commands, insufficient sample count, prediction model selection, or disk headroom, and hand off a cleanup plan without putting full project file lists into the prompt. Full label-ID scans must remain deferred during selection and run only at manual-truth acceptance or strict training-readiness validation.

The visible entry is now the Material Processing Center. Registered pages live in `AntSleap/ui/material_intake_registry.py`. The two PDF pages still use `pdf_evidence` because they are connected to the workbench. A new intake page must register its own `source_workbench` and leave `connected_to_workbench` false until it has an explicit import contract. For `pdf_evidence`, Ask Agent routing must preserve the stage 0 discovery/acquisition context. If the user has no PDF folder yet, the Agent should load `taxonomy-paper-finder` from `vendor/ant-code/config/skills/taxonomy-paper-finder/SKILL.md`, confirm whether the need is daily monitoring, topic search, selected-paper acquisition, or batch harvest, and ask before downloading. If PDFs already exist, it can continue directly to key/model readiness and screening/extraction setup.

## 17. Validation Expectations

Use focused tests when modifying a route.

Common commands:

```powershell
python -m unittest tests.test_agent_context_routes
python -m unittest tests.test_tif_project tests.test_tif_part_extraction tests.test_tif_local_axis_reslice tests.test_tif_local_axis_batch tests.test_tif_local_axis_ai
python -m unittest tests.test_tif_workbench tests.test_tif_gpu_volume_canvas
python -m unittest tests.test_gui_smoke
python scripts\run_validation_suite.py --suite round5_traceability --timeout 900
python scripts\run_validation_suite.py --suite round5_inference --suite round5_mesh --suite round5_local_axis_risk --timeout 900
python scripts\run_validation_suite.py --suite v250_release_audit --timeout 300
python scripts\run_validation_suite.py --timeout 300
git diff --check
```

The v2.4.10 baseline remains available as `v2410_release_audit`, with the historical `v249_post_release_audit` alias kept for compatibility. TaxaMask v2.5.0 adds the independent, release-only `v250_release_audit` for compact label storage, asset identity, materialization reuse, disk preflight, SQLite v3, cleanup lifecycle, TIF backend integration, Agent context, and the storage-panel controls. It currently loads 90 unique tests, including physical directory-alias normalization for macOS `/var` and `/private/var`, and is intentionally excluded from `DEFAULT_ORDER` so its module coverage does not inflate the normal validation inventory through duplicate counting. A v2.5.0 release requires a fresh successful run on the frozen commit plus Windows, Ubuntu, macOS, Embedded Agent Center, and Paper Distill checks for that same commit. These results establish tested software integrity and workflow continuity, not biological annotation accuracy.

Embedded Ant-Code tool results are capped at 256 KiB before they enter model context. A large `list_files` result must be marked `truncated` while preserving its tool success/failure metadata; it must not force a new first-turn TaxaMask context into immediate compaction. A gateway response with no visible text and no tool call is an output-health failure and receives one concise repair retry instead of being accepted as a placeholder-only answer.

Ant-Code 1.3 embedded validation currently covers 119 syntax-checked runtime files, 62 byte-matched Dashboard assets, 14 embedded Node tests, 11 browser tests, 96 Qt GUI smoke tests, 2 TIF Agent tests, and TaxaMask contract/routing tests. Offline mock gateway verification is isolated from user configuration, endpoints, and credentials. The authenticated bootstrap/status/trust/shutdown sequence is also exercised against a real local 1.3 server. The separate upstream Ant-Code comparison suite currently has 119 passing tests; TaxaMask's embedded gate remains authoritative for its intentionally different project-scoped configuration policy.

Use the TaxaMask environment above for GUI/TIF validation. Do not install PySide6 into the default Python environment to satisfy skipped GUI tests.

For TIF renderer changes, validate both:

- GPU path does not fall back unexpectedly.
- CPU fallback still gives a usable preview when GPU is unavailable.

For Local Axis changes, validate:

- source Z and output Z overlay labels do not overlap.
- output axis endpoint/body dragging updates the draft and summary.
- roll reference picking uses the observation-side clip plane.
- exported reslice item loads its own `image.tif`.
- source TIFF and original part volume remain unchanged.
- `training_sample` is written and manifest export reads it.

## 18. Files That Must Stay Out Of Public Commits

Do not commit:

- private TIF/CT stacks
- exported part/reslice TIFFs
- local TaxaMask project JSON
- SQLite databases
- model weights/checkpoints/training runs
- API keys, gateway tokens, private runtime configs, `.env`
- `.lab-agent/config.json`
- `.lab-agent/sessions/`
- generated local outputs
- private design drafts or development logs

Use `.tmp_validation/` for disposable validation artifacts and clean it before finishing.

## 19. Maintainer Guidance For Future Agents

When the user asks about a behavior, explain it in research workflow terms first.

For example:

- what the program is doing
- why it matters for annotation, review, training, export, or trustworthiness
- what tradeoff it creates

Prefer stable, auditable solutions over clever shortcuts. The user needs to process real research datasets, including large AntScan batches and thousands of 2D/STL candidate images. Data safety and recovery matter more than hidden automation.

Do not assume TIF/CT is fully validated across taxa. The data model is generic, but current validation is mainly AntScan ant CT work.

## 20. Whole-Brain To Brain-Region Input Cleaning

Current reusable implementation:

- `AntSleap/core/tif_brain_input_cleaning.py`
- `scripts/prepare_brain_region_input.py`
- `tests/test_tif_brain_input_cleaning.py`

The whole-brain model output is not trusted as an unrestricted crop boundary. The cleaner keeps only the dominant component for the accepted mask value, removes rejected fragments, preserves 20 um of CT context, adds up to 54 um of crop margin, resamples explicitly to the Dataset606 5.4 um grid, and writes a JSON quality audit. Automatic brain-region prediction is allowed only when component dominance, mask fraction, and physical field of view pass the training-profile gate. A failed case receives a `REVIEW_ONLY` locator candidate and must not continue automatically.

The 2026-07-31 regression used physical GPU 1 and preserved all source reslices. `antscan_processed_5x_24-43 / part_1` passed the gate. Compared on the same constrained grid, Dataset606's central-complex candidate changed from 139 voxels in 6 fragments to 158 voxels in 1 component; this improves continuity but is not an accuracy measurement because no manual region truth exists. B original still produced no central-complex label. S-29 failed the physical-FOV gate: its accepted whole-brain extent is about 1118 x 770 x 1705 um, far outside the converted-ant training envelope. Its fixed-size locator candidate visibly removes lateral tissue, so it remains review-only and was not predicted through the new automatic path.

Run-scoped evidence is under:

`TaxaMask_outputs/tif_projects/legacy_AntSleap_project/runs/model_comparison/brain_input_cleaning_v2_20260731`

Do not interpret a quality-gate pass as anatomical validation. It means only that the input construction matches the recorded training conditions closely enough to permit a candidate prediction. Whole-brain and five-region results still require human anatomical review until a labeled ant micro-CT validation set exists.

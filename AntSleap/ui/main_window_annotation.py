import copy

try:
    from AntSleap.ui.main_window_stage6_dependencies import *
except ImportError:
    from ui.main_window_stage6_dependencies import *

try:
    from AntSleap.core.annotation_display import classify_image_entry, classify_part
except ImportError:
    from core.annotation_display import classify_image_entry, classify_part

from PySide6.QtCore import QObject


class MainWindowAnnotationMixin:
    def _auto_boxes_for_canvas(self, image_path):
        splitter = getattr(self.project, "split_auto_boxes_by_source", None)
        if callable(splitter):
            try:
                model_boxes, vlm_boxes = splitter(image_path)
                return model_boxes if isinstance(model_boxes, dict) else {}, vlm_boxes if isinstance(vlm_boxes, dict) else {}
            except Exception:
                pass
        auto_boxes = self.project.get_auto_boxes(image_path)
        if not isinstance(auto_boxes, dict):
            return {}, {}
        meta = {}
        get_meta = getattr(self.project, "get_auto_box_meta", None)
        if callable(get_meta):
            try:
                meta = get_meta(image_path)
            except Exception:
                meta = {}
        meta = meta if isinstance(meta, dict) else {}
        model_boxes = {}
        vlm_boxes = {}
        for part_name, box in auto_boxes.items():
            part_meta = meta.get(part_name, {}) if isinstance(meta.get(part_name), dict) else {}
            if part_meta.get("source") == AUTO_BOX_SOURCE_VLM:
                vlm_boxes[part_name] = box
            else:
                model_boxes[part_name] = box
        return model_boxes, vlm_boxes

    def _refresh_current_canvas_boxes(self):
        if not self.current_image:
            return
        model_auto_boxes, vlm_auto_boxes = self._auto_boxes_for_canvas(self.current_image)
        self.canvas.set_boxes(
            self.project.get_boxes(self.current_image),
            model_auto_boxes,
            self._current_shrink_loose_boxes(),
            vlm=vlm_auto_boxes,
        )

    def _refresh_annotation_box_constraints(self):
        if not hasattr(self, "canvas"):
            return
        context = dict(getattr(self, "current_blink_context", {}) or self._current_blink_context())
        ratio = None
        lock_parent_ratio = True
        if hasattr(self, "check_lock_parent_box_ratio"):
            lock_parent_ratio = self.check_lock_parent_box_ratio.isChecked()
        if (
            self._active_box_tool_role() in {"sam", "annotation"}
            and lock_parent_ratio
            and context.get("role") == "parent"
        ):
            ratio = self._parent_box_aspect_ratio(context.get("parent_part"))
        self.canvas.set_annotation_box_aspect_ratio(ratio)

    def _active_box_tool_role(self):
        if hasattr(self, "radio_loose_shrink_box") and self.radio_loose_shrink_box.isChecked():
            return "shrink"
        if hasattr(self, "radio_annotation_box") and self.radio_annotation_box.isChecked():
            return "annotation"
        if hasattr(self, "radio_box") and self.radio_box.isChecked():
            return "sam"
        return "other"

    def on_enhancement_changed(self):
        self.canvas.set_enhancements(0, 1.0)

    def on_tool_changed(self):
        if self.radio_magic.isChecked():
            self.canvas.set_mode("MAGIC_WAND")
            self._refresh_annotation_box_constraints()
        elif self.radio_box.isChecked():
            self.canvas.set_mode("BOX_PROMPT")
            self._refresh_annotation_box_constraints()
        elif self.radio_annotation_box.isChecked() or self.radio_loose_shrink_box.isChecked():
            self.canvas.set_mode("ANNOTATION_BOX")
            self._refresh_annotation_box_constraints()
        elif self.radio_scale.isChecked():
            self.canvas.set_mode("SCALE")
            self._refresh_annotation_box_constraints()
        else:
            self.canvas.set_mode("DRAW")
            self._refresh_annotation_box_constraints()

    def on_magic_wand_clicked(self, x, y):
        self._request_sam_point(x, y)

    def on_magic_box_completed(self, x1, y1, x2, y2):
        self._request_sam_box(x1, y1, x2, y2)

    def _sam_worker_ready(self):
        return bool(
            self.sam_worker
            and getattr(self.sam_worker, "model", None) is not None
            and not getattr(self, "sam_base_reload_pending", False)
            and not getattr(self, "sam_decoder_apply_pending", None)
        )

    def _on_sam_model_loaded(self):
        self.sam_base_reload_pending = False
        pending = getattr(self, "sam_decoder_apply_pending", None)
        if isinstance(pending, dict) and pending.get("worker_request_queued"):
            return
        apply_pending = getattr(self, "_queue_pending_sam_decoder_to_worker", None)
        if pending and callable(apply_pending):
            apply_pending()
            return
        self.log(tr("SAM Model Loaded and Ready!", self.current_lang))

    def _on_sam_model_load_error(self, message):
        self.sam_base_reload_pending = False
        pending = getattr(self, "sam_decoder_apply_pending", None)
        if isinstance(pending, dict) and pending.get("worker_request_queued"):
            return
        fail_pending = getattr(self, "_fail_pending_sam_decoder", None)
        if pending and callable(fail_pending):
            fail_pending(
                "sam_worker_base_load_failed",
                message=str(message),
                reload_worker=False,
            )
            return
        self.log(str(message))

    def _begin_sam_prompt(self):
        if not self.current_image:
            return None
        if not self._sam_worker_ready():
            self.ensure_sam_preloaded()
            self.log(tr("SAM is still loading. Try the box again after the ready message.", self.current_lang))
            return None
        if self.sam_busy:
            self.log(tr("SAM is still processing the previous prompt. Please wait a moment.", self.current_lang))
            return None
        part = self._current_part_name()
        if not part:
            return None
        self.sam_busy = True
        self.pending_sam_part = part
        self.pending_sam_image = self.current_image
        self.pending_sam_description = self._annotation_description_text()
        self.pending_sam_project_context = self._capture_project_task_context()
        return self.current_image, part

    def _request_sam_point(self, x, y):
        prompt = self._begin_sam_prompt()
        if not prompt:
            return
        image_path, _part = prompt
        self.sam_point_requested.emit(image_path, float(x), float(y))

    def _request_sam_box(self, x1, y1, x2, y2):
        prompt = self._begin_sam_prompt()
        if not prompt:
            return
        image_path, _part = prompt
        self.sam_box_requested.emit(image_path, float(x1), float(y1), float(x2), float(y2))

    def on_annotation_box_completed(self, x1, y1, x2, y2):
        part = self._current_part_name()
        clean_box = _clean_box([x1, y1, x2, y2])
        if not self.current_image or not part or not clean_box:
            return

        context = self._current_blink_context()
        if self._active_box_tool_role() == "shrink":
            if context.get("role") != "child":
                self._warn_blink_context(
                    tr("Blink shrink start boxes are only used for child structures. Select a child structure first.", self.current_lang)
                )
                return
            update_loose_box = getattr(self.project, "update_shrink_loose_box", None)
            if callable(update_loose_box):
                update_loose_box(self.current_image, part, clean_box, save=False)
            self._refresh_current_canvas_boxes()
            self.log(tr("Saved Blink shrink start box for {0}.", self.current_lang).format(part))
        else:
            existing_points = self.project.get_labels(self.current_image).get(part, [])
            self.project.update_label(
                self.current_image,
                part,
                existing_points,
                self._annotation_description_text(),
                box=clean_box,
                save=False,
            )
            self._refresh_current_canvas_boxes()
            if context.get("role") == "child" and context.get("parent_part"):
                self.project.remember_blink_context_parent(part, context.get("parent_part"), save=False)
            self.log(tr("Saved manual ROI box for {0}.", self.current_lang).format(part))
        self._schedule_project_save()
        self._refresh_canvas_part_display()
        self._refresh_blink_refine_state()

    def on_sam_mask_generated(self, pts, box=None):
        image_path = self.pending_sam_image or self.current_image
        part = self.pending_sam_part or self._current_part_name()
        description_text = self.pending_sam_description
        task_context = dict(getattr(self, "pending_sam_project_context", {}) or {})
        self.sam_busy = False
        self.pending_sam_part = None
        self.pending_sam_image = None
        self.pending_sam_description = ""
        self.pending_sam_project_context = {}
        if task_context and not self._project_task_context_matches(task_context):
            self._log_stale_project_task_result("sam_mask_result", task_context)
            return
        if image_path and part:
            self._apply_sam_generated_polygon(
                part,
                pts,
                box,
                image_path=image_path,
                description_text=description_text,
            )

    def _usable_polygon_points(self, pts):
        if not pts:
            return []
        clean_points = []
        for point in pts:
            if not point or len(point) < 2:
                continue
            try:
                clean_points.append([float(point[0]), float(point[1])])
            except (TypeError, ValueError):
                continue
        return clean_points if len(clean_points) >= 3 else []

    def _apply_sam_generated_polygon(self, part, pts, box=None, image_path=None, description_text=None):
        target_image = image_path or self.current_image
        if not target_image or not part:
            return
        clean_points = self._usable_polygon_points(pts)
        if not clean_points:
            self.log(tr("SAM did not return a usable outline. Existing labels were kept.", self.current_lang))
            return
        snapshot_fn = getattr(self.project, "snapshot_part_annotation", None)
        snapshot = snapshot_fn(target_image, part) if callable(snapshot_fn) else None
        existing_points = (snapshot or {}).get("points") if (snapshot or {}).get("had_part") else None
        if existing_points and len(existing_points) >= 3:
            entry = (self.project.project_data.get("labels") or {}).get(
                self.project._image_data_key(target_image),
                {},
            )
            decision = resolve_part_training_trust(entry, part)
            if decision.get("state") == "confirmed":
                image_name = os.path.basename(str(target_image)) or str(target_image)
                reply = themed_yes_no_question(
                    self,
                    tr("Replace confirmed outline?", self.current_lang),
                    tr(
                        "SAM generated a new outline for {0} on {1}. This will replace the confirmed outline. The new result will stay as a review-pending draft until you confirm it.",
                        self.current_lang,
                    ).format(part, image_name),
                    confirm_role=BUTTON_ROLE_COMMIT,
                )
                if reply != QMessageBox.Yes:
                    self.log(tr("Kept the confirmed outline for {0}.", self.current_lang).format(part))
                    return
        label_description = "" if description_text is None else str(description_text)
        if label_description.strip() == "Auto-Annotated":
            label_description = ""
        clean_box = _clean_box(box) if box is not None else None
        restore_fn = getattr(self.project, "restore_part_annotation", None)
        try:
            self.project.update_label(
                target_image,
                part,
                clean_points,
                label_description or None,
                auto_box=clean_box,
                save=False,
                training_source=TRAINING_SOURCE_MODEL,
                training_review_status=TRAINING_REVIEW_DRAFT,
                training_accepted_via="",
            )
            if clean_box:
                update_auto_box = getattr(self.project, "update_auto_box", None)
                if callable(update_auto_box):
                    update_auto_box(
                        target_image,
                        part,
                        clean_box,
                        source_meta={
                            "source": AUTO_BOX_SOURCE_MODEL,
                            "review_status": AUTO_BOX_REVIEW_DRAFT,
                        },
                        save=False,
                    )
            label_entry = (self.project.project_data.get("labels") or {}).get(
                self.project._image_data_key(target_image),
                {},
            )
            boxes = label_entry.get("boxes")
            if isinstance(boxes, dict):
                boxes.pop(part, None)
        except Exception:
            if callable(restore_fn) and snapshot:
                restore_fn(snapshot, save=False)
            raise
        self._last_replaced_annotation = snapshot
        canvas = getattr(self, "canvas", None)
        save_state = getattr(canvas, "save_state", None)
        if callable(save_state) and existing_points:
            try:
                save_state()
            except Exception:
                pass
        self._schedule_project_save()
        is_current_image = bool(self.current_image) and self._same_project_image_path(target_image, self.current_image)
        if is_current_image:
            self.canvas.set_polygons(self.project.get_labels(self.current_image))
            self._refresh_current_canvas_boxes()
        self._refresh_current_image_list_status(target_image)
        if is_current_image and self.check_morpho.isChecked():
            self.update_measurements(part)
        if is_current_image:
            self._refresh_blink_refine_state()
        self.log(
            tr(
                "Saved a review-pending SAM outline for {0}. Confirm this part or use the existing AI draft buttons before training.",
                self.current_lang,
            ).format(part)
        )
        if is_current_image:
            self._refresh_canvas_part_display()

    def on_sam_prompt_failed(self, message):
        self.sam_busy = False
        self.pending_sam_part = None
        self.pending_sam_image = None
        self.pending_sam_description = ""
        self.pending_sam_project_context = {}
        if message:
            self.log(str(message))

    def on_polygon_completed(self, p, pts, box=None, image_path=None, description_text=None):
        target_image = image_path or self.current_image
        if target_image:
            if not pts:
                # Empty points means DELETE
                self.project.delete_label(target_image, p, save=False)
            else:
                if description_text is None and hasattr(self, "instance_combo") and p != self._current_part_name():
                    description_text = self.project.get_part_description(target_image, p)
                label_description = self._annotation_description_text() if description_text is None else str(description_text)
                if label_description.strip() == "Auto-Annotated":
                    label_description = ""
                self.project.update_label(target_image, p, pts, label_description, box=box, save=False)
            self._schedule_project_save()
            is_current_image = bool(self.current_image) and self._same_project_image_path(target_image, self.current_image)
            if is_current_image:
                self.canvas.set_polygons(self.project.get_labels(self.current_image))
                self._refresh_current_canvas_boxes()
            self._refresh_current_image_list_status(target_image)
            if is_current_image and self.check_morpho.isChecked():
                self.update_measurements(p)
            if is_current_image:
                self._refresh_blink_refine_state()
            if is_current_image:
                self._refresh_canvas_part_display()

    def _label_entry_for_image(self, image_path):
        if not image_path or not hasattr(self, "project"):
            return {}
        key_fn = getattr(self.project, "_image_data_key", None)
        key = key_fn(image_path) if callable(key_fn) else image_path
        entry = (self.project.project_data or {}).get("labels", {}).get(key, {})
        return entry if isinstance(entry, dict) else {}

    def _refresh_canvas_part_display(self):
        if not hasattr(self, "canvas"):
            return
        entry = self._label_entry_for_image(self.current_image)
        if hasattr(self, "instance_combo"):
            old_key = self._current_part_name()
            self._sync_instance_controls()
            if old_key != self._current_part_name():
                self._activate_contour()
        mapping = {}
        canvas_parts = getattr(self.canvas, "polygons", {}) or {}
        for part_name in set(canvas_parts) | set(entry.get("parts") or {}):
            state = classify_part(entry, part_name)
            caption = ""
            if state["kind"] == "conflict":
                caption = tr("needs check", self.current_lang)
            elif state["kind"] == "draft":
                source = tr(state["source_label_key"], self.current_lang) if state.get("source_label_key") else tr("AI draft", self.current_lang)
                caption = f"{tr('review-pending', self.current_lang)} · {source}"
            elif state["kind"] == "confirmed":
                source = tr(state["source_label_key"], self.current_lang) if state.get("source_label_key") else tr("hand-drawn", self.current_lang)
                caption = f"{tr('confirmed', self.current_lang)} · {source}"
            mapping[part_name] = {"kind": state["kind"], "caption": caption}
        legend = [
            tr("Same color = same structure. Dashed = pending. Thick = selected.", self.current_lang),
        ]
        captions = {
            "manual": tr("[manual box]", self.current_lang),
            "vlm": tr("[VLM draft]", self.current_lang),
            "auto": tr("[model box]", self.current_lang),
            "shrink": tr("[shrink start]", self.current_lang),
        }
        setter = getattr(self.canvas, "set_part_display", None)
        if callable(setter):
            setter(mapping, legend_lines=legend, box_captions=captions)

    def _on_annotation_history_checkpoint(self):
        if not self.current_image:
            return
        key_fn = getattr(self.project, "_image_data_key", None)
        key = key_fn(self.current_image) if callable(key_fn) else self.current_image
        history = getattr(self, "_annotation_entry_history", None)
        if history is None:
            self._annotation_entry_history = []
            self._annotation_entry_redo = []
            history = self._annotation_entry_history
        if len(history) > 20:
            history.pop(0)
        history.append({"image": key, "entry": copy.deepcopy(self._label_entry_for_image(key))})
        self._annotation_entry_redo = []

    def _on_annotation_history_cleared(self):
        self._annotation_entry_history = []
        self._annotation_entry_redo = []

    def _on_annotation_polygons_restored(self, restored, previous, direction="undo"):
        if not self.current_image:
            return
        key_fn = getattr(self.project, "_image_data_key", None)
        current_key = key_fn(self.current_image) if callable(key_fn) else self.current_image
        current_entry = copy.deepcopy(self._label_entry_for_image(current_key))
        history = list(getattr(self, "_annotation_entry_history", []) or [])
        redo = list(getattr(self, "_annotation_entry_redo", []) or [])
        snapshot = None
        if str(direction or "undo") == "redo":
            if redo:
                snapshot = redo.pop()
                history.append({"image": current_key, "entry": current_entry})
        elif history:
            snapshot = history.pop()
            redo.append({"image": current_key, "entry": current_entry})
        self._annotation_entry_history = history
        self._annotation_entry_redo = redo
        if snapshot and snapshot.get("image") == current_key:
            restore = getattr(self.project, "restore_image_labels", None)
            if callable(restore):
                restore(current_key, snapshot.get("entry") or {}, save=False)
                self._schedule_project_save()
                self.canvas.set_polygons(self.project.get_labels(self.current_image))
                self._refresh_current_canvas_boxes()
                self._refresh_current_image_list_status(self.current_image)
                self._refresh_blink_refine_state()
                self._refresh_canvas_part_display()
                return
        restored = restored if isinstance(restored, dict) else {}
        previous = previous if isinstance(previous, dict) else {}
        for part in set(previous) - set(restored):
            self.project.delete_label(self.current_image, part, save=False)
        for part, points in restored.items():
            self.project.update_label(
                self.current_image,
                part,
                points,
                save=False,
                preserve_training_truth=True,
            )
        self._schedule_project_save()
        self._refresh_current_canvas_boxes()
        self._refresh_current_image_list_status(self.current_image)
        self._refresh_blink_refine_state()
        self._refresh_canvas_part_display()

    def toggle_morphometrics(self, state):
        on = self.check_morpho.isChecked()
        self.radio_scale.setVisible(on)
        self.group_morpho.setVisible(on)
        p = self._current_part_name()
        if on and p:
            self.update_measurements(p)

    def on_scale_defined(self, lpx):
        v, ok = QInputDialog.getDouble(self, tr("Scale Tool", self.current_lang), tr("mm:", self.current_lang), 1.0, 0.001, 1000.0, 3)
        if ok and self.current_image:
            try:
                self.project.set_scale(self.current_image, lpx/v, save=False)
            except TypeError:
                self.project.set_scale(self.current_image, lpx/v)
            self._schedule_project_save()
            self.refresh_ui()

    def update_measurements(self, p):
        if not self.current_image or not p:
            return
        sc = self.project.get_scale(self.current_image)
        if not sc:
            self.label_measurements.setText(tr("No Scale.", self.current_lang))
            return
        pts = self.project.get_labels(self.current_image).get(p)
        if pts and len(pts) > 2:
            import cv2
            pts_np = np.array(pts, dtype=np.float32)
            a = cv2.contourArea(pts_np) / (sc*sc)
            peri = cv2.arcLength(pts_np, True) / sc
            self.label_measurements.setText(tr("Area: {0:.4f} mm2\nPeri: {1:.4f} mm", self.current_lang).format(a, peri))
        else:
            self.label_measurements.setText(tr("No Polygon.", self.current_lang))

    def _auto_annotation_source_meta(self, source=AUTO_BOX_SOURCE_MODEL):
        return {
            "source": source,
            "review_status": AUTO_BOX_REVIEW_DRAFT,
        }

    def _can_replace_existing_auto_annotation(self, image_path, part_name, new_source):
        existing_points = self.project.get_labels(image_path).get(part_name, [])
        if existing_points and not self._is_unconfirmed_ai_draft(image_path, part_name):
            return False
        existing_auto_boxes = self.project.get_auto_boxes(image_path)
        has_auto_box = isinstance(existing_auto_boxes, dict) and part_name in existing_auto_boxes
        if not existing_points and not has_auto_box:
            return True
        existing_status = self._auto_box_review_status_for_part(image_path, part_name)
        if existing_status == AUTO_BOX_REVIEW_CONFIRMED:
            return False
        existing_source = self._auto_box_source_for_part(image_path, part_name)
        if new_source == AUTO_BOX_SOURCE_VLM:
            return existing_source == AUTO_BOX_SOURCE_VLM
        return True

    def init_sam(self):
        if self.sam_thread and self.sam_thread.isRunning():
            return
        if self.sam_worker and getattr(self.sam_worker, "model", None) is not None:
            return
        engine = getattr(self, "engine", None)
        mp = str(
            getattr(engine, "base_sam_path", "")
            or os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "weights",
                "sam_b.pt",
            )
        )
        base_checkpoint_bytes = getattr(
            engine,
            "_verified_base_sam_bytes",
            None,
        )
        base_identity = dict(
            getattr(engine, "verified_base_sam_identity", {}) or {}
        )
        self.log(tr("Initializing SAM (Segment Anything) on active compute device...", self.current_lang))
        self.sam_thread = QThread()
        # Pass current epsilon to worker
        self.sam_worker = SAMWorker(
            model_type=mp,
            poly_epsilon=self.inf_poly_epsilon,
            device=self.runtime_device,
            base_checkpoint_bytes=base_checkpoint_bytes,
            base_reference=str(base_identity.get("reference") or mp),
            base_fingerprint=base_identity or None,
        )
        self.sam_worker.moveToThread(self.sam_thread)
        self.sam_thread.started.connect(self.sam_worker.load_model)
        queued_connection = Qt.ConnectionType.QueuedConnection
        if hasattr(self.sam_worker, "predict_point"):
            self.sam_point_requested.connect(self.sam_worker.predict_point, queued_connection)
        if hasattr(self.sam_worker, "predict_box"):
            self.sam_box_requested.connect(self.sam_worker.predict_box, queued_connection)
        self.sam_base_reload_requested.connect(
            self.sam_worker.reload_base_model,
            queued_connection,
        )
        self._connect_sam_worker_runtime_protocol(self.sam_worker)
        self.sam_worker.mask_generated.connect(self.on_sam_mask_generated)
        if hasattr(self.sam_worker, "prompt_failed"):
            self.sam_worker.prompt_failed.connect(self.on_sam_prompt_failed)
        self.sam_worker.model_loaded.connect(self._on_sam_model_loaded)
        self.sam_worker.model_load_error.connect(self._on_sam_model_load_error)
        self.sam_base_reload_pending = True
        self.sam_thread.start()

    def _connect_sam_worker_runtime_protocol(self, worker):
        if worker is None:
            return False
        owner_id = id(self)
        if getattr(worker, "_taxamask_runtime_protocol_owner", None) == owner_id:
            return True
        connection_type = (
            Qt.ConnectionType.QueuedConnection
            if isinstance(worker, QObject)
            else Qt.ConnectionType.DirectConnection
        )

        def connect_queued(signal, callback):
            try:
                signal.connect(callback, connection_type)
            except TypeError:
                signal.connect(callback)

        if hasattr(worker, "reload_base_model_with_options"):
            connect_queued(
                self.sam_base_reload_options_requested,
                worker.reload_base_model_with_options,
            )
        if hasattr(worker, "apply_runtime_bundle"):
            connect_queued(
                self.sam_runtime_apply_requested,
                worker.apply_runtime_bundle,
            )
        if hasattr(worker, "runtime_apply_succeeded"):
            connect_queued(
                worker.runtime_apply_succeeded,
                self._on_sam_runtime_apply_succeeded,
            )
        if hasattr(worker, "runtime_apply_failed"):
            connect_queued(
                worker.runtime_apply_failed,
                self._on_sam_runtime_apply_failed,
            )
        worker._taxamask_runtime_protocol_owner = owner_id
        return hasattr(worker, "apply_runtime_bundle")

    def _sam_base_reload_options(self):
        engine = getattr(self, "engine", None)
        model_type = str(getattr(engine, "base_sam_path", "") or "sam_b.pt")
        identity = dict(
            getattr(engine, "verified_base_sam_identity", {}) or {}
        )
        return {
            "model_type": model_type,
            "device_preference": self.runtime_device,
            "poly_epsilon": self.inf_poly_epsilon,
            "base_checkpoint_payload": getattr(
                engine,
                "_verified_base_sam_bytes",
                None,
            ),
            "base_reference": str(identity.get("reference") or model_type),
            "base_expected": identity or None,
        }

    def _request_sam_base_reload(self):
        if getattr(self, "sam_base_reload_pending", False):
            return False
        worker = self.sam_worker
        thread = self.sam_thread
        if worker is not None and thread is not None and thread.isRunning():
            self.sam_base_reload_pending = True
            if hasattr(worker, "reload_base_model_with_options") and hasattr(
                self,
                "sam_base_reload_options_requested",
            ):
                self.sam_base_reload_options_requested.emit(
                    self._sam_base_reload_options()
                )
            else:
                self.sam_base_reload_requested.emit()
            return True
        if worker is not None and thread is not None:
            self.sam_base_reload_pending = True
            try:
                thread.start()
                if hasattr(worker, "reload_base_model_with_options") and hasattr(
                    self,
                    "sam_base_reload_options_requested",
                ):
                    self.sam_base_reload_options_requested.emit(
                        self._sam_base_reload_options()
                    )
            except Exception:
                self.sam_base_reload_pending = False
                raise
            return True

        if thread is not None and thread.isRunning():
            thread.quit()
            thread.wait(5000)
        self.sam_thread = None
        self.sam_worker = None
        self.init_sam()
        return self.sam_worker is not None

    def ensure_sam_preloaded(self):
        started = False
        if not self._sam_worker_ready():
            started = self._request_sam_base_reload()

        if self._preload_engine_parts_model_async():
            started = True
        return started

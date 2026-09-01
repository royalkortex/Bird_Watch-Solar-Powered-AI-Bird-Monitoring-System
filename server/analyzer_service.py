import json
import os
import shutil
import tempfile
import threading
import time
import traceback
from pathlib import Path

import numpy as np
from PIL import Image
from ultralytics import YOLO

import birder
from birder.inference.classification import infer_image

from db import connect, local_now_naive

ROI_MAIN = (0.05, 0.20, 0.95, 0.92)
ROI_LEFT = (0.00, 0.18, 0.45, 0.72)
ROI_RIGHT = (0.55, 0.18, 1.00, 0.72)


class AnalyzerService:
    def __init__(self, config_manager):
        self.config_manager = config_manager
        self.stop_event = threading.Event()
        self.thread = None
        self.status_lock = threading.RLock()
        self.status = {
            "running": False,
            "state": "starting",
            "last_error": None,
            "last_photo_id": None,
            "models_loaded": False,
            "yolo_model": None,
            "species_model": None,
        }
        self.loaded_signature = None
        self.yolo_model = None
        self.birder_net = None
        self.birder_info = None
        self.birder_transform = None
        self.birder_labels = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, name="birdwatch-analyzer", daemon=True)
        self.thread.start()

    def get_status(self):
        with self.status_lock:
            return dict(self.status)

    def request_reload(self):
        self.loaded_signature = None

    def _set_status(self, **kwargs):
        with self.status_lock:
            self.status.update(kwargs)

    @staticmethod
    def _normalize_label(label):
        if label is None:
            return "unknown"
        return str(label).strip()

    @staticmethod
    def _build_label_lookup(model_info):
        if hasattr(model_info, "class_to_idx"):
            value = getattr(model_info, "class_to_idx")
            if isinstance(value, dict) and value:
                return {idx: label for label, idx in value.items()}
        candidates = ["class_to_label", "classes", "labels", "class_names", "idx_to_class", "index_to_label"]
        for attr in candidates:
            if hasattr(model_info, attr):
                value = getattr(model_info, attr)
                if value:
                    return value
        for attr in ["metadata", "info", "config"]:
            if not hasattr(model_info, attr):
                continue
            nested = getattr(model_info, attr)
            if not nested:
                continue
            if hasattr(nested, "class_to_idx"):
                value = getattr(nested, "class_to_idx")
                if isinstance(value, dict) and value:
                    return {idx: label for label, idx in value.items()}
            for sub in candidates:
                if hasattr(nested, sub):
                    value = getattr(nested, sub)
                    if value:
                        return value
        return None

    @staticmethod
    def _lookup_label(idx, lookup):
        if lookup is None:
            return str(idx)
        if isinstance(lookup, dict):
            return str(lookup.get(idx, lookup.get(str(idx), idx)))
        if isinstance(lookup, (list, tuple)) and 0 <= idx < len(lookup):
            return str(lookup[idx])
        return str(idx)

    def _ensure_models(self, cfg):
        signature = self.config_manager.analyzer_signature()
        if signature == self.loaded_signature and self.yolo_model is not None and self.birder_net is not None:
            return

        acfg = cfg["analyzer"]
        self._set_status(state="loading_models", models_loaded=False, last_error=None)
        print(f"[analyzer] Loading YOLO: {acfg['yolo_model']}", flush=True)
        yolo = YOLO(acfg["yolo_model"])

        model_type = acfg.get("species_model_type", "birder").strip().lower()
        if model_type != "birder":
            raise RuntimeError("Birdwatch currently supports species_model_type=birder in the single-container build")

        birder_name = acfg["species_model"].split("/")[-1]
        print(f"[analyzer] Loading Birder: {birder_name}", flush=True)
        net, info = birder.load_pretrained_model(birder_name, inference=True)
        size = birder.get_size_from_signature(info.signature)
        transform = birder.classification_transform(size, info.rgb_stats)
        labels = self._build_label_lookup(info)

        self.yolo_model = yolo
        self.birder_net = net
        self.birder_info = info
        self.birder_transform = transform
        self.birder_labels = labels
        self.loaded_signature = signature
        self._set_status(
            state="idle",
            models_loaded=True,
            yolo_model=acfg["yolo_model"],
            species_model=acfg["species_model"],
        )

    def _birder_predict(self, image_path):
        result = infer_image(self.birder_net, image_path, self.birder_transform)
        if isinstance(result, dict):
            probs = result.get("probs") or result.get("probabilities")
        elif isinstance(result, tuple) and result:
            probs = result[0]
        else:
            probs = result
        if probs is None:
            raise RuntimeError(f"Unexpected Birder result: {type(result)}")
        if isinstance(probs, dict):
            top3 = sorted(probs.items(), key=lambda x: x[1], reverse=True)[:3]
            return [{"label": self._normalize_label(k), "score": float(v)} for k, v in top3]
        arr = np.asarray(probs).squeeze()
        if arr.ndim != 1:
            raise RuntimeError(f"Unexpected Birder probability shape: {arr.shape}")
        indexed = sorted(enumerate(arr.tolist()), key=lambda x: float(x[1]), reverse=True)[:3]
        return [
            {"label": self._normalize_label(self._lookup_label(idx, self.birder_labels)), "score": float(score)}
            for idx, score in indexed
        ]

    def _detect_bird(self, image_path, confidence):
        results = self.yolo_model(image_path, conf=confidence, verbose=False)
        detected = []
        best_box = None
        best_conf = 0.0
        for result in results:
            names = result.names
            if result.boxes is None:
                continue
            for box in result.boxes:
                cls_id = int(box.cls[0].item())
                conf = float(box.conf[0].item())
                cls_name = str(names.get(cls_id, cls_id)).lower()
                detected.append({"class": cls_name, "confidence": round(conf, 4)})
                if cls_name == "bird" and conf > best_conf:
                    best_conf = conf
                    best_box = [float(v) for v in box.xyxy[0].tolist()]
        return best_box, best_conf, detected

    @staticmethod
    def _crop_roi(image_path, roi, out_path):
        with Image.open(image_path) as img:
            w, h = img.size
            x1 = int(w * roi[0]); y1 = int(h * roi[1]); x2 = int(w * roi[2]); y2 = int(h * roi[3])
            img.crop((x1, y1, x2, y2)).save(out_path)
        return out_path

    @staticmethod
    def _crop_box(image_path, box, out_path):
        with Image.open(image_path) as img:
            w, h = img.size
            x1, y1, x2, y2 = box
            pad_x = (x2 - x1) * 0.12
            pad_y = (y2 - y1) * 0.12
            crop = (
                max(0, int(x1 - pad_x)), max(0, int(y1 - pad_y)),
                min(w, int(x2 + pad_x)), min(h, int(y2 + pad_y)),
            )
            img.crop(crop).save(out_path)
        return out_path

    def _detect_with_rois(self, full_path, confidence, workdir):
        scans = []
        box, conf, objects = self._detect_bird(full_path, confidence)
        scans.append({"scan": "full", "objects": objects})
        if box is not None:
            return True, conf, "full", full_path, box, scans

        for name, roi in [("roi_main", ROI_MAIN), ("roi_left", ROI_LEFT), ("roi_right", ROI_RIGHT)]:
            roi_path = str(Path(workdir) / f"{name}.jpg")
            self._crop_roi(full_path, roi, roi_path)
            box, conf, objects = self._detect_bird(roi_path, confidence)
            scans.append({"scan": name, "objects": objects})
            if box is not None:
                return True, conf, name, roi_path, box, scans
        return False, 0.0, "none", full_path, None, scans

    def _classify_species(self, image_path, threshold):
        top3 = self._birder_predict(image_path)[:3]
        if not top3:
            return "unknown", "unknown", 0.0, []
        best = top3[0]
        raw = self._normalize_label(best["label"])
        score = float(best["score"])
        if score < threshold:
            return "unknown", raw, score, top3
        return raw, raw, score, top3

    @staticmethod
    def _get_next_photo(conn):
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, device_id, filepath
                FROM photos
                WHERE analysis_status = 'pending'
                ORDER BY id ASC
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            """)
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return None
            cur.execute("UPDATE photos SET analysis_status='processing' WHERE id=%s", (row["id"],))
            conn.commit()
            return row

    @staticmethod
    def _is_new_species(conn, device_id, species, photo_id):
        if not species or species.lower() == "unknown":
            return False
        with conn.cursor() as cur:
            cur.execute("""
                SELECT 1 FROM photos
                WHERE device_id=%s AND id<>%s AND analysis_status='done'
                  AND is_bird=true AND species=%s
                LIMIT 1
            """, (device_id, photo_id, species))
            return cur.fetchone() is None

    @staticmethod
    def _update_success(conn, photo_id, device_id, is_bird, species, species_raw, confidence, top3, objects, notes):
        is_new = AnalyzerService._is_new_species(conn, device_id, species, photo_id) if is_bird else False
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE photos SET
                    is_bird=%s, species=%s, species_raw=%s, confidence=%s,
                    top3_predictions=%s, detected_objects=%s, notes=%s,
                    is_new_species=%s, analysis_status='done', analyzed_at=%s
                WHERE id=%s
            """, (
                is_bird, species, species_raw, confidence,
                json.dumps(top3, ensure_ascii=False), json.dumps(objects, ensure_ascii=False), notes,
                is_new, local_now_naive(), photo_id,
            ))
        conn.commit()

    @staticmethod
    def _update_error(conn, photo_id, message):
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE photos SET analysis_status='error', notes=%s, analyzed_at=%s WHERE id=%s
            """, (message[:2000], local_now_naive(), photo_id))
        conn.commit()

    def _process_photo(self, conn, row, cfg):
        photo_id = row["id"]
        full_path = row["filepath"]
        if not os.path.exists(full_path):
            raise FileNotFoundError(full_path)
        acfg = cfg["analyzer"]
        workdir = tempfile.mkdtemp(prefix=f"birdwatch-{photo_id}-")
        try:
            found, det_conf, mode, source, box, objects = self._detect_with_rois(
                full_path, float(acfg["yolo_confidence"]), workdir
            )
            if not found:
                if bool(acfg.get("classify_full_image_if_no_crop", False)):
                    species, raw, score, top3 = self._classify_species(full_path, float(acfg["species_confidence"]))
                    if species != "unknown":
                        self._update_success(conn, photo_id, row["device_id"], True, species, raw, score, top3, objects,
                                             "bird inferred by full-image classification fallback")
                        return
                self._update_success(conn, photo_id, row["device_id"], False, None, None, 0.0, [], objects,
                                     "no bird detected")
                return

            crop_path = str(Path(workdir) / "bird_crop.jpg")
            self._crop_box(source, box, crop_path)
            species, raw, score, top3 = self._classify_species(crop_path, float(acfg["species_confidence"]))
            notes = f"bird detected via {mode}; yolo_confidence={det_conf:.4f}"
            self._update_success(conn, photo_id, row["device_id"], True, species, raw, score, top3, objects, notes)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _run(self):
        self._set_status(running=True, state="starting")
        while not self.stop_event.is_set():
            cfg = self.config_manager.get()
            poll = max(1, int(cfg["analyzer"].get("poll_interval", 2)))
            try:
                self._ensure_models(cfg)
                conn = connect(cfg)
                try:
                    row = self._get_next_photo(conn)
                    if not row:
                        self._set_status(state="idle", last_error=None)
                        time.sleep(poll)
                        continue
                    self._set_status(state="processing", last_photo_id=row["id"], last_error=None)
                    try:
                        self._process_photo(conn, row, cfg)
                    except Exception as exc:
                        traceback.print_exc()
                        try:
                            self._update_error(conn, row["id"], str(exc))
                        except Exception:
                            traceback.print_exc()
                        self._set_status(state="error", last_error=str(exc))
                finally:
                    conn.close()
            except Exception as exc:
                traceback.print_exc()
                self._set_status(state="error", last_error=str(exc), models_loaded=self.yolo_model is not None)
                time.sleep(5)
        self._set_status(running=False, state="stopped")

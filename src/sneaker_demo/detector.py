"""Detección de zapatillas con Ultralytics YOLOE-26.

Decisiones:
- YOLOE (open-vocabulary) en lugar de un YOLO COCO: COCO no tiene clase
  "zapatilla", así que un YOLO estándar no serviría sin entrenar desde cero.
- Text prompt ("sneaker", "running shoe", "athletic shoe") en lugar de visual
  prompt: es reproducible sin imágenes de referencia y las clases llegan con
  nombre legible en los resultados.
- Modelo lazy + singleton con lock: los pesos pesan cientos de MB y Gradio
  invoca los handlers desde varios hilos. Se carga una vez y se comparte.
- NMS agnóstico (por defecto en YOLOE) + dedupe por IoU: evita que la misma
  zapatilla aparezca dos veces cuando coincide con dos prompts parecidos.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import numpy as np

from .config import CONFIG

if TYPE_CHECKING:
    from ultralytics import YOLOE

CLASSES = ["sneaker", "running shoe", "athletic shoe"]

_lock = threading.Lock()
_model: "YOLOE | None" = None


def get_model() -> "YOLOE":
    """Devuelve la única instancia de YOLOE (la descarga de pesos ocurre aquí)."""
    global _model
    with _lock:
        if _model is None:
            from ultralytics import YOLOE

            _model = YOLOE(CONFIG.resolved_model())
            # set_classes() descarga el codificador de texto la primera vez
            # (mobileclip2_b.ts, ~254 MB) y cachea los embeddings de prompt.
            _model.set_classes(CLASSES)
        return _model


def detect(image: np.ndarray, conf: float | None = None) -> list[dict]:
    """Detecta zapatillas en una imagen BGR/RGB uint8.

    Devuelve una lista de dicts con bbox, confianza, clase y máscara opcional.
    Lista vacía si no hay detecciones (caso normal, no un error).
    """
    model = get_model()
    conf = CONFIG.conf_threshold if conf is None else conf

    with _lock:  # el modelo no es reentrante
        results = model.predict(
            image,
            conf=conf,
            iou=CONFIG.iou_dedupe,
            imgsz=CONFIG.infer_size,
            verbose=False,
        )

    out: list[dict] = []
    for r in results:
        boxes = r.boxes
        if boxes is None or len(boxes) == 0:
            continue
        masks = r.masks.data if r.masks is not None else None
        for i in range(len(boxes)):
            x1, y1, x2, y2 = boxes.xyxy[i].cpu().numpy().astype(int)
            mask = None
            if masks is not None:
                # La máscara viene en el tamaño de inferencia; se reescala a la
                # imagen original para que bbox y mask compartan coordenadas.
                m = masks[i].cpu().numpy().astype(np.uint8)
                mh, mw = m.shape
                h, w = image.shape[:2]
                if (mh, mw) != (h, w):
                    import cv2

                    m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
                mask = m
            out.append(
                {
                    "bbox": [int(x1), int(y1), int(x2), int(y2)],
                    "confidence": float(boxes.conf[i].cpu()),
                    "class_name": str(r.names[int(boxes.cls[i])]),
                    "mask": mask,
                }
            )

    return _dedupe(out)


def _dedupe(dets: list[dict], iou_threshold: float | None = None) -> list[dict]:
    """Elimina cajas que se solapan demasiado (mismo objeto detectado 2 veces).

    YOLOE ya aplica NMS agnóstico, pero con prompts de texto solapados
    ("sneaker"/"running shoe") aún puede quedar algún duplicado: esta segunda
    pasada es barata y garantiza el requisito de "sin duplicados".
    """
    thr = CONFIG.iou_dedupe if iou_threshold is None else iou_threshold
    dets = sorted(dets, key=lambda d: d["confidence"], reverse=True)
    kept: list[dict] = []
    for d in dets:
        if all(_iou(d["bbox"], k["bbox"]) < thr for k in kept):
            kept.append(d)
    return kept


def _iou(a: list[int], b: list[int]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / float(area_a + area_b - inter)

"""Pipeline: detecta -> recorta -> clasifica marca -> busca modelo -> anota.

Es la única puerta de entrada que usan foto, vídeo y webcam. Estar aquí
aislado es deliberado: si mañana se sustituye YOLOE por un detector entrenado
con imágenes de carreras de EYERACE, solo cambia `detector.py`; el resto del
pipeline y la UI no se tocan.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from . import catalog as catalog_mod
from . import classifier, detector
from .config import CONFIG
from .schemas import BrandResult, Detection, ModelResult, Prediction


def run(
    image_bgr: np.ndarray,
    conf: float | None = None,
    timestamp: float | None = None,
    classify: bool = True,
) -> tuple[Prediction, list[dict]]:
    """Ejecuta el pipeline completo. Devuelve (predicción, detecciones crudas).

    `classify=False` salta CLIP y el catálogo: es el camino rápido que usa la
    webcam cuando el usuario solo quiere ver bounding boxes en tiempo real.
    """
    t0 = time.perf_counter()
    raw = detector.detect(image_bgr, conf=conf)

    detections: list[Detection] = []
    for i, d in enumerate(raw, start=1):
        if not classify:
            brand = BrandResult(name=None, reason="Clasificación desactivada")
            model = ModelResult(name=None, reason="Clasificación desactivada")
        else:
            crop = classifier.crop_shoe(image_bgr, d["bbox"], d["mask"])
            if crop is None:
                # Recorte inválido: sin evidencia no hay marca ni modelo.
                brand = BrandResult(name=None, reason="Recorte demasiado pequeño")
                model = ModelResult(name=None, reason="Recorte demasiado pequeño")
            else:
                brand_name, brand_sim, ranked = classifier.classify_brand(crop)
                brand = BrandResult(
                    name=brand_name,
                    similarity=brand_sim,
                    reason=None if brand_name else "Similitud de marca insuficiente",
                    ranked=ranked,
                )
                emb = classifier.embed_image(crop)
                b, m, s, matches, reason = catalog_mod.search(emb)
                model = ModelResult(
                    name=m, brand=b, similarity=s, reason=reason, top_matches=matches
                )

        detections.append(
            Detection(
                shoe_id=i,
                class_name=d["class_name"],
                detection_confidence=d["confidence"],
                bbox=d["bbox"],
                brand=brand,
                model=model,
                timestamp=timestamp,
            )
        )

    import torch

    pred = Prediction(
        detections=detections,
        image_size=[image_bgr.shape[1], image_bgr.shape[0]],
        device="cuda" if torch.cuda.is_available() else "cpu",
        elapsed_ms=(time.perf_counter() - t0) * 1000,
    )
    return pred, raw


def annotate(image_bgr: np.ndarray, raw: list[dict], pred: Prediction | None = None) -> np.ndarray:
    """Dibuja cajas, máscara semitransparente y etiquetas sobre la imagen."""
    out = image_bgr.copy()
    for i, d in enumerate(raw, start=1):
        x1, y1, x2, y2 = d["bbox"]
        if d["mask"] is not None:
            overlay = out.copy()
            overlay[d["mask"].astype(bool)] = (0, 200, 120)
            out = cv2.addWeighted(overlay, 0.30, out, 0.70, 0)
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 220, 60), 2)

        label = f"#{i} {d['class_name']} {d['confidence']:.2f}"
        if pred is not None and i - 1 < len(pred.detections):
            det = pred.detections[i - 1]
            brand = det.brand.name or "Desconocida"
            model = det.model.name or "Modelo no identificado"
            label = f"#{i} {brand} | {model} ({d['confidence']:.2f})"

        # Fondo al texto: sin él la etiqueta se lee mal sobre fotos claras.
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
        cv2.rectangle(out, (x1, max(0, y1 - th - 8)), (x1 + tw + 4, y1), (0, 0, 0), -1)
        cv2.putText(
            out, label, (x1 + 2, y1 - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2
        )
    return out

"""Tests del pipeline, del dedupe y de los esquemas de salida.

Unitarios (sin pesos): dedupe por IoU, esquemas JSON/CSV, anotación.
Integración (con pesos, marcado): el pipeline completo sobre una imagen.

Separarlos es deliberado: `pytest` debe pasar en una máquina sin descargar
nada; el test de integración se ejecuta con `pytest -m integracion`.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from sneaker_demo.detector import _dedupe, _iou
from sneaker_demo.schemas import BrandResult, Detection, ModelResult, Prediction


# ------------------------------- unitarios --------------------------------
def test_iou_identical_is_one():
    b = [10, 10, 100, 100]
    assert _iou(b, b) == pytest.approx(1.0)


def test_iou_disjoint_is_zero():
    assert _iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0


def test_dedupe_removes_overlapping_duplicates():
    dets = [
        {"bbox": [10, 10, 100, 100], "confidence": 0.9, "class_name": "sneaker", "mask": None},
        {"bbox": [12, 12, 102, 102], "confidence": 0.8, "class_name": "running shoe", "mask": None},
        {"bbox": [300, 300, 400, 400], "confidence": 0.7, "class_name": "sneaker", "mask": None},
    ]
    kept = _dedupe(dets, iou_threshold=0.5)
    assert len(kept) == 2
    assert kept[0]["confidence"] == 0.9  # se conserva el más fiable


def test_dedupe_empty():
    assert _dedupe([]) == []


def _sample_pred() -> Prediction:
    return Prediction(
        detections=[
            Detection(
                shoe_id=1,
                class_name="running shoe",
                detection_confidence=0.91,
                bbox=[120, 230, 340, 420],
                brand=BrandResult(name="Nike", similarity=0.78, ranked=[]),
                model=ModelResult(
                    name="Pegasus 41", brand="Nike", similarity=0.86,
                    top_matches=[{"brand": "Nike", "model": "Pegasus 41", "similarity": 0.86}],
                ),
                timestamp=2.5,
            ),
            Detection(
                shoe_id=2,
                class_name="sneaker",
                detection_confidence=0.55,
                bbox=[10, 10, 80, 80],
                brand=BrandResult(name=None, similarity=0.12,
                                  reason="Similitud de marca insuficiente"),
                model=ModelResult(name=None, reason="Catálogo vacío o no encontrado"),
            ),
        ],
        image_size=[640, 480],
        device="cuda",
        elapsed_ms=12.0,
    )


def test_json_structure_matches_spec():
    data = json.loads(_sample_pred().to_json())
    assert set(data.keys()) >= {"detections", "image_size", "device"}
    d = data["detections"][0]
    assert d["shoe_id"] == 1
    assert d["brand"] == {"name": "Nike", "source": "clip_zero_shot",
                          "similarity": 0.78, "reason": None, "ranked": []}
    assert d["model"]["name"] == "Pegasus 41"
    assert d["bbox"] == [120, 230, 340, 420]
    assert d["timestamp"] == 2.5


def test_unknown_values_are_null_with_reason():
    d = json.loads(_sample_pred().to_json())["detections"][1]
    assert d["brand"]["name"] is None
    assert d["brand"]["reason"]
    assert d["model"]["name"] is None
    assert d["model"]["reason"]


def test_csv_has_one_row_per_detection():
    rows = _sample_pred().to_csv().strip().splitlines()
    assert len(rows) == 3  # cabecera + 2 detecciones
    assert rows[0].startswith("shoe_id,class,detection_confidence")
    assert "Desconocida" in rows[2]
    assert "Modelo no identificado" in rows[2]


def test_csv_without_detections_only_header():
    assert Prediction().to_csv().strip().splitlines() == [
        "shoe_id,class,detection_confidence,brand,brand_similarity,"
        "model,model_similarity,model_brand,x1,y1,x2,y2,timestamp,reason"
    ]


def test_annotate_returns_same_shape():
    from sneaker_demo import pipeline

    img = np.zeros((120, 160, 3), dtype=np.uint8)
    raw = [{"bbox": [10, 10, 80, 60], "confidence": 0.9,
            "class_name": "sneaker", "mask": None}]
    out = pipeline.annotate(img, raw, _sample_pred())
    assert out.shape == img.shape
    assert not np.array_equal(out, img)  # algo se ha dibujado


# ----------------------------- integración --------------------------------
@pytest.mark.integration
def test_pipeline_end_to_end_on_synthetic_image():
    """Requiere los pesos descargados (primera ejecución con Internet)."""
    pytest.importorskip("ultralytics")
    from sneaker_demo import pipeline

    # Imagen con un rectángulo: YOLOE puede o no detectar algo sobre ruido,
    # lo que se valida es que el pipeline corre, serializa y no truena.
    img = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
    pred, raw = pipeline.run(img, conf=0.05)
    assert isinstance(pred.detections, list)
    json.loads(pred.to_json())
    annotated = pipeline.annotate(img, raw, pred)
    assert annotated.shape == img.shape

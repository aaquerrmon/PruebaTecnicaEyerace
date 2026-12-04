"""Esquemas de resultados estructurados.

Dataclasses planas (sin pydantic) porque la única necesidad es serializar a
JSON/CSV y validar a mano; añadir pydantic sería una dependencia más para el
mismo resultado. `null` + `reason` es el contrato para "no identificado".
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class BrandResult:
    name: str | None  # None => 'Desconocida' (sin evidencia suficiente)
    source: str = "clip_zero_shot"
    similarity: float | None = None
    reason: str | None = None
    # Top-N completo de marcas, para que la UI pueda mostrar el ranking.
    ranked: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ModelResult:
    name: str | None  # None => 'Modelo no identificado'
    source: str = "visual_catalog"
    similarity: float | None = None
    brand: str | None = None
    reason: str | None = None
    top_matches: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Detection:
    shoe_id: int
    class_name: str
    detection_confidence: float
    bbox: list[int]  # [x1, y1, x2, y2] en píxeles de la imagen original
    brand: BrandResult
    model: ModelResult
    timestamp: float | None = None  # segundos; solo en vídeo/webcam
    inference_ms: float | None = None


@dataclass
class Prediction:
    detections: list[Detection] = field(default_factory=list)
    image_size: list[int] = field(default_factory=lambda: [0, 0])
    device: str = "cpu"
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def to_csv(self) -> str:
        """Una fila por detección. Si no hay detecciones, solo la cabecera."""
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "shoe_id",
                "class",
                "detection_confidence",
                "brand",
                "brand_similarity",
                "model",
                "model_similarity",
                "model_brand",
                "x1",
                "y1",
                "x2",
                "y2",
                "timestamp",
                "reason",
            ]
        )
        for d in self.detections:
            writer.writerow(
                [
                    d.shoe_id,
                    d.class_name,
                    f"{d.detection_confidence:.4f}",
                    d.brand.name or "Desconocida",
                    "" if d.brand.similarity is None else f"{d.brand.similarity:.4f}",
                    d.model.name or "Modelo no identificado",
                    "" if d.model.similarity is None else f"{d.model.similarity:.4f}",
                    d.model.brand or "",
                    *d.bbox,
                    "" if d.timestamp is None else f"{d.timestamp:.3f}",
                    d.brand.reason or d.model.reason or "",
                ]
            )
        return buf.getvalue()

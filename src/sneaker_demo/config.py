"""Configuración centralizada.

Todas las decisiones que un usuario puede querer cambiar viven aquí, leídas de
variables de entorno para no requerir reiniciar código para retocarlas. Se lee
una sola vez al importar el módulo (singleton implícito del módulo): es la
forma más simple de compartir un único objeto de configuración entre todas las
pestañas de Gradio sin pasar parámetros por todas las capas.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Raíz del proyecto: .../src/sneaker_demo/config.py -> subir 3 niveles.
ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Config:
    # --- Detección -------------------------------------------------------
    # YOLOE-26s-seg es el checkpoint recomendado por Ultralytics para GPU; el
    # 'n' es para CPU/edge. Se elige solo porque la VRAM manda: en una 8 GB el
    # 's' corre holgado y el 'm' no aporta lo suficiente para una demo.
    yoloe_model: str = field(default_factory=lambda: _env("YOLOE_MODEL", ""))
    conf_threshold: float = field(default_factory=lambda: _env_float("CONF_THRESHOLD", 0.30))
    iou_dedupe: float = field(default_factory=lambda: _env_float("IOU_DEDUPE", 0.55))
    infer_size: int = field(default_factory=lambda: _env_int("INFER_SIZE", 640))

    # --- Zero-shot de marca ---------------------------------------------
    # Umbral de similitud para aceptar una marca. Calibrado con fotos reales
    # (ver README "Calibración del umbral de marca"): zapatillas reales miden
    # 0.27-0.30 con ViT-B/32; por debajo no hay evidencia -> 'Desconocida'.
    # OJO: se midió un Adidas clasificado como Puma: la marca es SIEMPRE una
    # estimación, nunca una etiqueta verificada.
    brand_min_similarity: float = field(
        default_factory=lambda: _env_float("BRAND_MIN_SIMILARITY", 0.25)
    )

    # --- Catálogo visual --------------------------------------------------
    catalog_dir: Path = field(default_factory=lambda: ROOT / "data" / "catalog")
    # Umbral absoluto de similitud para aceptar un modelo del catálogo...
    catalog_min_similarity: float = field(
        default_factory=lambda: _env_float("CATALOG_MIN_SIMILARITY", 0.72)
    )
    # ...y margen mínimo entre el 1.º y el 2.º resultado: si el mejor y el
    # segundo están casi igual de cerca, la evidencia es ambigua -> 'Modelo no
    # identificado'. Evita presentar como exacta una coincidencia dudosa.
    # Calibrado con hold-out sobre las 111 fotos del catálogo (ver README):
    #   margen 0.00 -> 74% de aciertos entre los aceptados
    #   margen 0.05 -> 89% de aciertos entre los aceptados  (elegido)
    #   margen 0.08 -> 94%, pero rechaza demasiadas fotos
    catalog_min_margin: float = field(
        default_factory=lambda: _env_float("CATALOG_MIN_MARGIN", 0.05)
    )
    top_k: int = 3

    # --- Vídeo ------------------------------------------------------------
    frame_stride: int = field(default_factory=lambda: _env_int("FRAME_STRIDE", 5))

    # --- Webcam -----------------------------------------------------------
    # Entre 1 y 5 FPS: por encima la inferencia no da abasto y la UI se bloquea.
    webcam_fps: float = field(default_factory=lambda: _env_float("WEBCAM_FPS", 3.0))

    # --- Salidas ----------------------------------------------------------
    outputs_dir: Path = field(default_factory=lambda: ROOT / "outputs")

    # --- Preprocesamiento --------------------------------------------------
    crop_margin: float = 0.10  # 10% alrededor del recorte, en proporción
    min_crop_side: int = 48  # por debajo, el recorte es inútil para CLIP

    def resolved_model(self) -> str:
        """Checkpoint YOLOE a usar: override manual > GPU > CPU."""
        if self.yoloe_model:
            return self.yoloe_model
        try:
            import torch

            if torch.cuda.is_available():
                return "yoloe-26s-seg.pt"
        except Exception:  # noqa: BLE001 - torch podría faltar en tests ligeros
            pass
        return "yoloe-26n-seg.pt"


CONFIG = Config()

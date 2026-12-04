"""Tests de preprocesamiento y clasificación de marca.

El preprocesamiento (recorte + fondo neutro + tamaño mínimo) se testea sin
CLIP. El zero-shot de marca es un test de integración: necesita los pesos.
"""

from __future__ import annotations

import numpy as np
import pytest

from sneaker_demo.classifier import BRAND_PROMPTS, crop_shoe
from sneaker_demo.config import CONFIG


def _image(h=200, w=300):
    """Imagen sintética: mitad roja (la zapatilla), mitad verde (fondo)."""
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, : w // 2] = (0, 0, 200)  # BGR rojo
    img[:, w // 2 :] = (0, 200, 0)  # BGR verde
    return img


def test_crop_without_mask_keeps_pixels():
    img = _image()
    crop = crop_shoe(img, [10, 10, 150, 150], mask=None)
    assert crop is not None
    assert crop.shape[2] == 3  # devuelve RGB
    assert crop.shape[0] >= 140  # margen añadido


def test_crop_replaces_background_with_neutral_gray():
    img = _image()
    mask = np.zeros((200, 300), dtype=np.uint8)
    mask[10:150, 10:150] = 1  # solo la mitad roja es "zapatilla"
    crop = crop_shoe(img, [10, 10, 150, 150], mask=mask)

    h, w = crop.shape[:2]
    # Punto claramente dentro de la máscara (máscara = filas/cols 10-150):
    # debe conservar el rojo original en RGB.
    inner = crop[75, 75]
    assert inner[0] > 150 and inner[2] < 80  # rojo puro
    # Un píxel fuera de la máscara debe ser gris neutro, no verde.
    outside = crop[h // 2, w - 5]
    assert abs(int(outside[0]) - int(outside[1])) <= 2
    assert abs(int(outside[1]) - int(outside[2])) <= 2


def test_crop_too_small_returns_none():
    img = _image()
    assert crop_shoe(img, [10, 10, 30, 30], mask=None) is None


def test_crop_is_clamped_to_image_bounds():
    img = _image()
    # Bbox que sale de la imagen: no debe lanzar IndexError.
    crop = crop_shoe(img, [-50, -50, 1000, 1000], mask=None)
    assert crop is not None
    assert crop.shape[:2] == (200, 300)


def test_all_brands_have_multiple_prompts():
    """Cada marca debe promediar varios prompts (requisito del enunciado)."""
    assert len(BRAND_PROMPTS) == 17
    for brand, prompts in BRAND_PROMPTS.items():
        assert len(prompts) >= 3, f"{brand} tiene menos de 3 prompts"


def test_config_env_override(monkeypatch):
    monkeypatch.setenv("CONF_THRESHOLD", "0.77")
    from sneaker_demo import config as config_mod

    cfg = config_mod.Config()
    assert cfg.conf_threshold == pytest.approx(0.77)
    # Valor inválido -> no rompe, cae al default.
    monkeypatch.setenv("CONF_THRESHOLD", "not-a-number")
    assert config_mod.Config().conf_threshold == pytest.approx(0.30)

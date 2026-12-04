"""Tests del catálogo visual: sin pesos de CLIP, embeddings inyectados.

El punto crítico a cubrir es el requisito de negocio:
"Ninguna coincidencia supera los umbrales -> Modelo no identificado".
"""

from __future__ import annotations

import numpy as np
import pytest

from sneaker_demo import catalog
from sneaker_demo.config import CONFIG


def _write_catalog(root, entries):
    """Crea data/catalog/<Marca>/<Modelo>/ref.jpg para cada entrada."""
    paths = []
    for brand, model in entries:
        d = root / brand / model
        d.mkdir(parents=True, exist_ok=True)
        p = d / "reference1.jpg"
        p.write_bytes(b"fake")
        paths.append(p)
    return paths


def _embedder(mapping, dim=8):
    """Embedder fijo: cada ruta devuelve un vector predefinido y normalizado."""

    def fn(path):
        return mapping[path.name]

    return fn


def test_empty_catalog_returns_unknown(tmp_path):
    brand, model, sim, matches, reason = catalog.search(
        np.ones(8, dtype=np.float32), embed_fn=lambda p: np.ones(8), catalog_dir=tmp_path
    )
    assert brand is None and model is None
    assert "Catálogo vacío" in reason


def test_high_similarity_returns_model(tmp_path, monkeypatch):
    _write_catalog(tmp_path, [("Nike", "Pegasus_41")])
    monkeypatch.setattr(CONFIG, "catalog_min_similarity", 0.5)
    monkeypatch.setattr(CONFIG, "catalog_min_margin", 0.01)

    target = np.zeros(8, dtype=np.float32)
    target[0] = 1.0
    emb = _embedder({"reference1.jpg": target})

    brand, model, sim, matches, reason = catalog.search(
        target, embed_fn=emb, catalog_dir=tmp_path
    )
    assert (brand, model) == ("Nike", "Pegasus 41")  # '_' -> ' '
    assert reason is None
    assert sim > 0.99
    assert len(matches) == 1


def test_low_similarity_returns_unknown(tmp_path, monkeypatch):
    """Requisito: similitud débil NO se presenta como identificación."""
    _write_catalog(tmp_path, [("Nike", "Pegasus_41"), ("Adidas", "Adios_Pro_4")])
    monkeypatch.setattr(CONFIG, "catalog_min_similarity", 0.9)
    monkeypatch.setattr(CONFIG, "catalog_min_margin", 0.01)

    a = np.zeros(8, dtype=np.float32); a[0] = 1.0
    b = np.zeros(8, dtype=np.float32); b[1] = 1.0

    def emb_path(path):
        return a if "Nike" in str(path) else b

    brand, model, sim, matches, reason = catalog.search(
        np.array([0, 0, 1, 0, 0, 0, 0, 0], dtype=np.float32),
        embed_fn=emb_path,
        catalog_dir=tmp_path,
    )
    assert brand is None and model is None
    assert reason == "Similitud por debajo del umbral"
    assert len(matches) == 2  # el ranking sí se muestra, la identificación no


def test_ambiguous_margin_returns_unknown(tmp_path, monkeypatch):
    """Dos casi-iguales -> evidencia ambigua, no se elige uno."""
    _write_catalog(tmp_path, [("Nike", "Pegasus_41"), ("Nike", "Vaporfly_3")])
    monkeypatch.setattr(CONFIG, "catalog_min_similarity", 0.5)
    monkeypatch.setattr(CONFIG, "catalog_min_margin", 0.05)  # margen exigido

    q = np.array([1, 1, 0, 0, 0, 0, 0, 0], dtype=np.float32)
    q /= np.linalg.norm(q)
    # 0.90 y 0.88: ambos superan el umbral pero están a 0.02 de distancia.
    e1 = np.array([1, 0.5, 0, 0, 0, 0, 0, 0], dtype=np.float32); e1 /= np.linalg.norm(e1)
    e2 = np.array([0.5, 1, 0, 0, 0, 0, 0, 0], dtype=np.float32); e2 /= np.linalg.norm(e2)

    def emb_path(path):
        return e1 if "Pegasus" in str(path) else e2

    brand, model, sim, matches, reason = catalog.search(
        q, embed_fn=emb_path, catalog_dir=tmp_path
    )
    assert brand is None and model is None
    assert reason == "Coincidencias ambiguas"
    assert sim > 0.5  # la similitud se informa aunque no se identifique


def test_cache_is_reused(tmp_path, monkeypatch):
    _write_catalog(tmp_path, [("Nike", "Pegasus_41")])
    calls = {"n": 0}

    def counting(path):
        calls["n"] += 1
        v = np.ones(8, dtype=np.float32)
        return v

    catalog.load_index(counting, tmp_path)
    assert calls["n"] == 1
    catalog.load_index(counting, tmp_path)
    assert calls["n"] == 1  # segunda llamada: caché

    # Añadir una imagen invalida la clave -> se reconstruye entero el índice.
    _write_catalog(tmp_path, [("Nike", "Vaporfly_3")])
    catalog.load_index(counting, tmp_path)
    assert calls["n"] == 3  # 1 inicial + 2 de la reconstrucción completa


def test_cache_file_created(tmp_path):
    _write_catalog(tmp_path, [("Asics", "Metaspeed_Sky")])
    catalog.load_index(lambda p: np.ones(8, dtype=np.float32), tmp_path)
    assert list(tmp_path.glob(".embeddings_*.npz"))

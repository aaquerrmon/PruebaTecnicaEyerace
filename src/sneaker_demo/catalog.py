"""Catálogo visual: búsqueda por similitud coseno con NumPy.

Decisiones:
- NumPy en lugar de FAISS: el catálogo de una demo tiene decenas/fotografías
  de referencias, no millones. Un producto punto sobre una matriz normalizado
  es exacto, sin dependencia extra y sin índice que mantener.
- Caché en .npz claveado por (ruta, mtime, tamaño): se regenera solo cuando
  cambian las fotos. Se invalida también si se añaden/quitan archivos, porque
  la clave de la caché incluye el listado completo.
- Estructura del catálogo = etiquetas: data/catalog/<Marca>/<Modelo>/*.jpg.
  Añadir un modelo es copiar fotos en una carpeta; no hay que reentrenar nada.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from .config import CONFIG

IMG_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def _files(catalog_dir: Path) -> list[tuple[str, str, Path]]:
    """Lista (marca, modelo, ruta) de todas las imágenes del catálogo."""
    out = []
    if not catalog_dir.is_dir():
        return out
    for brand_dir in sorted(p for p in catalog_dir.iterdir() if p.is_dir()):
        for model_dir in sorted(p for p in brand_dir.iterdir() if p.is_dir()):
            for img in sorted(model_dir.iterdir()):
                if img.suffix.lower() in IMG_SUFFIXES:
                    out.append((brand_dir.name, model_dir.name, img))
    return out


def _cache_key(files: list[tuple[str, str, Path]]) -> str:
    h = hashlib.sha256()
    for _, _, p in files:
        st = p.stat()
        h.update(f"{p}|{st.st_mtime_ns}|{st.st_size}".encode())
    # Incluye el modelo CLIP: si cambia, los embeddings viejos no valen.
    h.update(CONFIG.catalog_min_similarity.__repr__().encode())
    return h.hexdigest()[:16]


def load_index(
    embed_fn, catalog_dir: Path | None = None
) -> tuple[np.ndarray, list[tuple[str, str]]]:
    """Devuelve (matriz de embeddings normalizada, [(marca, modelo), ...]).

    `embed_fn` es callable inyectado para que los tests no necesiten CLIP.
    """
    catalog_dir = catalog_dir or CONFIG.catalog_dir
    files = _files(catalog_dir)
    if not files:
        return np.zeros((0, 1), dtype=np.float32), []

    cache_path = catalog_dir / f".embeddings_{_cache_key(files)}.npz"
    if cache_path.exists():
        data = np.load(cache_path, allow_pickle=False)
        return data["embeddings"], [tuple(x) for x in data["labels"]]

    from .classifier import embed_image

    fn = embed_fn or (lambda p: embed_image(_read_rgb(p)))
    embs, labels = [], []
    for brand, model, path in files:
        try:
            embs.append(fn(path))
            labels.append((brand, model))
        except Exception:  # noqa: BLE001 - una foto corrupta no rompe el catálogo
            continue
    if not embs:
        return np.zeros((0, 1), dtype=np.float32), []

    mat = np.stack(embs).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    # Limpia cachés anteriores: una sola caché viva, sin acumular basura.
    for old in catalog_dir.glob(".embeddings_*.npz"):
        if old != cache_path:
            old.unlink(missing_ok=True)
    np.savez_compressed(cache_path, embeddings=mat, labels=np.array(labels))
    return mat, labels


def _read_rgb(path: Path) -> np.ndarray:
    import cv2

    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f"No se pudo leer: {path}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def search(
    query_emb: np.ndarray,
    embed_fn=None,
    catalog_dir: Path | None = None,
    top_k: int | None = None,
) -> tuple[str | None, str | None, float | None, list[dict], str | None]:
    """Busca la zapatilla en el catálogo.

    Devuelve (marca, modelo, similitud, top_matches, motivo). Si no hay
    catálogo, o el mejor resultado no supera el umbral, o el margen entre el
    1.º y el 2.º es demasiado pequeño (evidencia ambigua), devuelve
    (None, None, None, matches, motivo) -> 'Modelo no identificado'.
    """
    top_k = top_k or CONFIG.top_k
    mat, labels = load_index(embed_fn, catalog_dir)
    if mat.shape[0] == 0:
        return None, None, None, [], "Catálogo vacío o no encontrado"

    sims = mat @ (query_emb / (np.linalg.norm(query_emb) + 1e-9))
    order = np.argsort(sims)[::-1]

    # Cada modelo tiene varias fotos: sin agrupar, el top-3 puede salir
    # lleno del mismo modelo. Se queda la MEJOR foto de cada modelo y de ahí
    # se toman los top_k distintos (más útil para el usuario).
    best_by_model: dict[tuple[str, str], float] = {}
    for i in order:
        key = (str(labels[i][0]), str(labels[i][1]))
        if key not in best_by_model:
            best_by_model[key] = float(sims[i])

    matches = [
        {
            "brand": brand,
            "model": model.replace("_", " "),
            "similarity": round(score, 4),
        }
        for (brand, model), score in list(best_by_model.items())[:top_k]
    ]
    if not matches:
        return None, None, None, [], "Catálogo vacío o no encontrado"
    best = matches[0]
    if best["similarity"] < CONFIG.catalog_min_similarity:
        return None, None, best["similarity"], matches, "Similitud por debajo del umbral"
    if len(matches) > 1 and (
        best["similarity"] - matches[1]["similarity"] < CONFIG.catalog_min_margin
    ):
        return None, None, best["similarity"], matches, "Coincidencias ambiguas"
    return best["brand"], best["model"], best["similarity"], matches, None

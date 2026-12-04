"""Regenera los embeddings del catálogo visual.

Uso:
    uv run python scripts/build_catalog.py [--force]

No hace falta ejecutarlo tras cada copia de fotos: `catalog.load_index()`
detecta archivos nuevos o modificados y reconstruye la caché sola. Este
script sirve para forzar una reconstrucción limpia (p. ej. tras cambiar de
modelo CLIP, algo que la caché ya detectaría por su clave).

Decisión: independiente del arranque de la app a propósito. Regenerar el
catálogo no debería obligar a cargar YOLOE ni a abrir Gradio.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sneaker_demo.catalog import load_index  # noqa: E402
from sneaker_demo.config import CONFIG  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force", action="store_true", help="Borra la caché antes de reconstruir"
    )
    args = parser.parse_args()

    if args.force:
        for old in CONFIG.catalog_dir.glob(".embeddings_*.npz"):
            old.unlink()

    mat, labels = load_index(embed_fn=None)  # usa CLIP real
    if mat.shape[0] == 0:
        print(f"Catálogo vacío: {CONFIG.catalog_dir}")
        print("Crea data/catalog/<Marca>/<Modelo>/*.jpg y vuelve a ejecutar.")
        return 1

    unique_models = sorted({f"{b} / {m}" for b, m in labels})
    print(f"Embeddings generados: {mat.shape[0]} imágenes, {len(unique_models)} modelos")
    for name in unique_models:
        print(f"  - {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

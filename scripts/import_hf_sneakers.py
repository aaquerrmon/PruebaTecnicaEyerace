"""Importador opcional del dataset Hugging Face `ipogorelov/sneakers`.

INDEPENDIENTE del arranque principal: nunca se ejecuta con la app; solo a
petición del usuario desde la terminal. No añade dependencias al proyecto: usa
la instalación efímera de uv.

    uv run --with datasets python scripts/import_hf_sneakers.py --limit 40

Decisiones:
- Descarga únicamente los LOTES (parquet de ~12 MB) necesarios hasta alcanzar
  `--limit`, en lugar del dataset completo (~93.000 imágenes, ~1,1 GB). El
  enunciado prohíbe descargar todo al arrancar.
- `datasets` no es dependencia de la app: si falta, se pide `uv add --group dev
  datasets` o se usa `uv run --with datasets`, como se muestra arriba.
- Guarda en data/catalog/<Marca>/<Modelo>/ respetando la estructura del
  catálogo: lo importado sirve directamente para la búsqueda visual.

LICENCIA: el dataset declara **MIT** en Hugging Face (verificado vía API en
2026-11). Revisa igualmente su README antes de uso comercial. Ver README.md
sección "Datasets y licencias".
"""

from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sneaker_demo.config import CONFIG  # noqa: E402

# Lotes localizados por muestreo (el dataset no está ordenado alfabéticamente
# de forma estricta): marcas que interesan a la demo de EYERACE.
BRAND_BATCHES = {
    "Adidas": ["01"],
    "Nike": ["25", "30", "40"],
    "Asics": ["66"],
    "Saucony": ["72"],
    "Puma": ["75"],
}


def _safe(name: str) -> str:
    """Normaliza nombres de carpeta: 'Air Max 90' -> 'Air_Max_90'."""
    name = re.sub(r"[^\w\s-]", "", name).strip()
    return re.sub(r"\s+", "_", name) or "sin_nombre"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=40, help="Máx. imágenes a guardar")
    parser.add_argument(
        "--brand", default="", help="Filtrar por marca (p. ej. Nike). Vacío: todas."
    )
    parser.add_argument(
        "--dest", type=Path, default=CONFIG.catalog_dir, help="Carpeta destino"
    )
    args = parser.parse_args()

    try:
        from datasets import load_dataset
        from PIL import Image
    except ImportError:
        print("Falta 'datasets'. Ejecuta con: uv run --with datasets python ...")
        return 1

    batches = BRAND_BATCHES
    if args.brand:
        batches = {k: v for k, v in batches.items() if k.lower() == args.brand.lower()}
        if not batches:
            print(f"Marca desconocida. Disponibles: {', '.join(BRAND_BATCHES)}")
            return 1

    saved = 0
    per_model: dict[str, int] = {}
    for brand, batch_list in batches.items():
        for batch in batch_list:
            if saved >= args.limit:
                break
            print(f"Descargando lote {batch} ({brand})…")
            try:
                ds = load_dataset(
                    "ipogorelov/sneakers",
                    data_files=f"dataset_batch_{batch}.parquet",
                    split="train",
                )
            except Exception as exc:  # noqa: BLE001 - red inestable: seguir con el resto
                print(f"  ! Lote {batch} no disponible ({type(exc).__name__}); continúo.")
                continue
            for row in ds:
                if saved >= args.limit:
                    break
                if row["brand"].lower() != brand.lower():
                    continue
                model = _safe(str(row["model"]))
                # El dataset contiene modelos basura ('1', '100'): si el nombre
                # no lleva letras, no es un modelo identificable.
                if not any(c.isalpha() for c in model):
                    continue
                key = f"{brand}/{model}"
                # Reparto equitativo: 3 fotos por modelo como máximo.
                if per_model.get(key, 0) >= 3:
                    continue
                out_dir = args.dest / _safe(brand) / model
                out_dir.mkdir(parents=True, exist_ok=True)
                img = Image.open(io.BytesIO(row["image"])).convert("RGB")
                idx = per_model.get(key, 0)
                img.save(out_dir / f"ref_{idx:02d}.jpg", quality=90)
                per_model[key] = idx + 1
                saved += 1
        if saved >= args.limit:
            break

    print(f"\nImportadas {saved} imágenes en {args.dest}")
    for key, n in sorted(per_model.items()):
        print(f"  - {key}: {n} fotos")
    print("\nEjecuta ahora: uv run python scripts/build_catalog.py --force")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

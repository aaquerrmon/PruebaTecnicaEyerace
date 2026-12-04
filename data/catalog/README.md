# Catálogo visual

Estructura obligatoria: **una carpeta por marca y una subcarpeta por modelo**.
Los embeddings se calculan solos a partir de esta estructura: las etiquetas de
marca y modelo salen de las rutas, no de metadatos.

```text
data/catalog/
├── Nike/
│   ├── Pegasus_41/
│   │   ├── reference1.jpg
│   │   └── reference2.jpg
│   └── Vaporfly_3/
│       └── reference1.jpg
├── Adidas/
│   └── Adizero_Adios_Pro_4/
│       └── reference1.jpg
└── ...
```

## Cómo añadir un modelo nuevo

1. Crea la carpeta `data/catalog/<Marca>/<Modelo>/` (usa `_` en lugar de
   espacios: `Clifton_10`).
2. Copia ahí fotos de referencia de esa zapatilla (1–5 fotos bastan; mejores
   fotos laterales sobre fondo limpio = mejor resultado).
3. Ejecuta:

   ```bash
   uv run python scripts/build_catalog.py
   ```

   Aunque no lo ejecutes, la app detecta los archivos nuevos y regenera la
   caché automáticamente en la primera consulta. El script sirve para forzar
   una reconstrucción limpia.

4. Reinicia la app si estaba abierta.

No hay que reentrenar el detector ni el clasificador: el catálogo es solo un
índice de embeddings que se consulta por similitud coseno.

## Caché

Los embeddings se guardan en `.embeddings_<hash>.npz` dentro de esta carpeta,
invalidado automáticamente por hash de (ruta, mtime, tamaño) de cada imagen.
Bórralo con `uv run python scripts/build_catalog.py --force` si sospechas
que está obsoleto.

## Formatos admitidos

`.jpg`, `.jpeg`, `.png`, `.webp`. Una imagen corrupta se salta sin romper el
resto del catálogo.

## Importar del dataset de Hugging Face (opcional)

```bash
uv add datasets   # solo si vas a usarlo; no es dependencia de la app
uv run python scripts/import_hf_sneakers.py --limit 50
uv run python scripts/build_catalog.py --force
```

Descarga únicamente la muestra indicada por `--limit`, nunca el dataset
completo. Revisa la licencia del dataset antes de usarlo (ver README).

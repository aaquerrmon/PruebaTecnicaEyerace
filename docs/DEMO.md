# Demo funcional · Detección y reconocimiento de zapatillas

> Documentación técnica de la demo que hay en este repositorio (cómo se arranca,
> qué hace cada módulo, calibración de umbrales y tests). El documento principal
> del proyecto, la propuesta técnica, está en el [`README.md`](../README.md).

Demo de Computer Vision que detecta zapatillas en fotos, vídeo y webcam, estima la
**marca** (zero-shot con OpenCLIP) e identifica el **modelo** buscando en un catálogo
visual local. Interfaz Gradio con tres pestañas, resultados en JSON/CSV y tests.

> **Aviso honesto**: la marca y el modelo son *estadísticos*, no etiquetas verificadas.
> Los umbrales están calibrados con datos reales (ver [Calibración](#calibración-de-umbrales))
> y cuando no hay evidencia suficiente la app devuelve **Desconocida** /
> **Modelo no identificado** en lugar de inventar una respuesta.

---

## Arranque

```bash
uv sync                 # instala dependencias (ya hecho en este entorno)
uv run python app.py    # abre la URL que imprime (http://127.0.0.1:7860)
```

- **Primera ejecución con Internet**: descarga `yoloe-26s-seg.pt` (~30 MB) y los pesos
  de OpenCLIP ViT-B/32 (~350 MB). En ejecuciones posteriores usa la caché local.
- Sin GPU se usa `yoloe-26n-seg.pt` automáticamente; se fuerza otro modelo con
  `YOLOE_MODEL=yoloe-26n-seg.pt` (ver `.env.example`).

## Qué hace cada pestaña

| Pestaña | Entrada | Salida |
|---|---|---|
| 📷 Fotografía | imagen JPG/PNG | imagen anotada, nº de zapatillas, marca, modelo, top-3, JSON |
| 🎬 Vídeo | MP4 / MOV / AVI | vídeo anotado (stride 1 de N), resumen + JSON con timestamps |
| 📹 Webcam | cámara en directo | streaming con métricas (inferencia ms, FPS), sin bloquear la UI |

## Arquitectura

```
app.py                     UI Gradio (3 pestañas) + handlers
src/sneaker_demo/
  detector.py      YOLOE (segmentación) + dedupe por IoU
  classifier.py    OpenCLIP zero-shot de marca (17 marcas, 3 prompts c/u)
  catalog.py       índice NumPy del catálogo + caché .npz + umbrales
  pipeline.py      detect → recortar → marca → modelo → anotar (puerta única)
  video_processor.py  vídeo por frames con stride + JSON
  config.py        toda la configuración (env vars) · schemas.py esquemas JSON/CSV
scripts/
  build_catalog.py      genera los embeddings del catálogo
  import_hf_sneakers.py importa fotos de HF al catálogo (opcional)
tests/            unitarios (sin pesos) + integración
data/catalog/<Marca>/<Modelo>/*.jpg    ← tus fotos de referencia
```

**Decisiones clave**

- **YOLOE** (ultralytics ≥ 8.4) con `set_classes(["sneaker","running shoe",
  "athletic shoe"])`: bbox + máscara + confianza, sin duplicados (NMS interno + dedupe
  por IoU propio). Devuelve 0 detecciones sin romper el pipeline.
- **OpenCLIP ViT-B/32 LAION** (`laion/CLIP-ViT-B-32-laion2B-s34B-b79K`): ligero,
  rápido en GPU y CPU. La marca sale de la similitud coseno entre el recorte y el
  promedio de 3 prompts por marca. La similitud **no** es una probabilidad.
- **Catálogo sin FAISS**: NumPy puro (`matriz @ vector`), con caché de embeddings
  claveada por hash de (ruta, mtime, tamaño). Suficiente para cientos/miles de fotos.
- **Modelos en singleton con lock**: se cargan una vez y se comparten entre pestañas
  (foto, vídeo y webcam no duplican memoria ni GPU).
- **`pipeline.run()` es la única puerta de entrada**: se puede sustituir YOLOE por otro
  detector sin tocar la UI.

## Datasets y licencias

El importador usa **`ipogorelov/sneakers`** en Hugging Face: ~93.000 fotos de
zapatillas con marca y modelo. Licencia **MIT** (verificada vía API de HF). Revisa
igualmente su README antes de cualquier uso comercial.

Alternativas documentadas para ampliar el catálogo:

| Dataset | Uso | Licencia |
|---|---|---|
| `ipogorelov/sneakers` (HF) | marca + modelo, fotos de producto | MIT |
| Open Images V7 (Google) | detección de `Sneaker`/`Shoe` (bounding boxes) | CC BY 4.0 |
| UT Zappos50K (UT Austin) | fotos de producto con atributos | uso no comercial (revisar términos) |

OJO: los modelos preentrenados (YOLOE, OpenCLIP) tienen sus propias licencias
(GPL-3.0 para ultralytics, licencias de pesos de LAION para OpenCLIP).

## Catálogo

```bash
# 1) importar fotos (opcional, no descarga el dataset completo)
uv run --with datasets python scripts/import_hf_sneakers.py --limit 40

# 2) generar embeddings
uv run python scripts/build_catalog.py --force
```

Estructura: `data/catalog/<Marca>/<Modelo>/*.jpg`. Con 3+ fotos por modelo suele
bastar. Ver `data/catalog/README.md`.

**Búsqueda**: similitud coseno entre el recorte y cada foto del catálogo; se queda la
mejor foto de cada modelo y se muestran los **top-3 distintos**. Un modelo solo se
acepta si supera `CATALOG_MIN_SIMILARITY` **y** el margen sobre el 2.º
(`CATALOG_MIN_MARGIN`); si no → `Modelo no identificado`.

## Calibración de umbrales

Medido en este entorno, no inventado:

**Marca (fotos reales, ViT-B/32, con máscara):**

| Foto | top-1 | similitud |
|---|---|---|
| Nike (detectada) | Nike ✓ | 0.270 |
| Adidas (detectada) | Puma ✗ | 0.295 |
| sin zapatilla (sin detección) | — | — |

→ `BRAND_MIN_SIMILARITY=0.25` deja pasar zapatillas reales (0.27–0.30).
Se midió que un Adidas puede salir como Puma: **la marca es siempre una estimación**.

**Modelo (hold-out sobre las 111 fotos del catálogo: cada foto como query,
excluida del índice):**

- Acierto top-1: **70,3 %** (78/111).
- Similitud del modelo correcto: media 0.763, p10 0.672.
- Precisión entre los aceptados según margen (umbral 0.72):

| margen | acepta | precisión |
|---|---|---|
| 0.00 | 90/111 | 74 % |
| 0.03 | 71/111 | 83 % |
| **0.05** | **57/111** | **89 %** ← por defecto |
| 0.08 | 34/111 | 94 % |

Es un trade-off: margen más alto = menos respuestas, más fiables.

## Tests

```bash
uv run pytest -q -m "not integration"   # unitarios, sin descargar pesos
uv run pytest -q                        # todo (incluye integración con pesos)
```

22 tests: catálogo (caché, hold-out de umbrales), clasificador (prompts, recorte con
máscara, "Desconocida") y pipeline end-to-end con imagen sintética.

## Limitaciones reales

- **Webcam no probada aquí**: el entorno no tiene cámara; sí está probado el handler
  de frames (throttle, métricas, frame `None` → "Esperando permiso de cámara…").
- La marca es zero-shot: sin fine-tuning, CLIP confunde marcas visualmente parecidas
  (medido: Adidas→Puma en una foto).
- El modelo solo se identifica si está en el catálogo local y supera los umbrales.
- La precisión del catálogo (70 % top-1 hold-out) sube al añadir más fotos por modelo.
- La primera inferencia tarda ~8 s (carga de pesos); las siguientes ~240 ms en RTX 5070.

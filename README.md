# EYERACE — Propuesta técnica Ander Aquerreta
Esto es lo que propongo para construir el sistema de visión por computador que va
del vídeo grabado en carrera hasta el dato final por corredor: **dorsal, marca y
modelo de zapatilla**. La fase 1 es solo calzado; el diseño deja el hueco para
meter después camisetas, bicis y accesorios sin rehacer nada.

---
## Escenario de referencia

| Parámetro | Valor |
|---|---|
| Corredores por carrera | 3.000 – 25.000 |
| Cámaras | 6 de media, GoPro 13, repartidas por el recorrido |
| Vídeo | +365 GB por carrera, 30 fps, 3 h por cámara |
| Carreras | 20 en 2027, más de 50 en 2029 |
| Plazo del informe | 10 días hábiles tras la carrera |
| Datos previos | 5.000 – 15.000 corredores ya revisados |

## 1. Arquitectura

### 1.1 El esquema de punta a punta

```
 ┌──────────┐   ┌──────────┐   ┌──────────────┐   ┌───────────────┐
 │  GoPro   │   │ Ingesta  │   │ Decodificado │   │   Detección   │
 │  (SD)    ├──►│ + copia  ├──►│ + sync entre ├──►│  de personas  │
 │ 30 fps   │   │          │   │  cámaras     │   │  + tracking   │
 └──────────┘   └──────────┘   └──────────────┘   └───────┬───────┘
                                                          │
              ┌───────────────────────────────────────────┘
              ▼
      ┌───────────────┐   ┌──────────────────┐   ┌────────────────────┐
      │   Limpieza    │   │ Selección de     │   │ Por corredor:      │
      │ público,      ├──►│ mejores frames   ├──►│  · dorsal (OCR)    │
      │ voluntarios,  │   │ sobre todo pies  │   │  · marca           │
      │ duplicados    │   │                  │   │  · modelo          │
      └───────────────┘   └──────────────────┘   └─────────┬──────────┘
                                                           ▼
      ┌───────────────┐   ┌──────────────────┐   ┌────────────────────┐
      │ Feedback de   ◄───┤  Revisión humana ◄──┤  Asociación        │
      │ revisión →    │   │  de lo dudoso    │   │  corredor↔dorsal↔  │
      │ reentreno     │   │                  │   │  material → JSON   │
      └───────────────┘   └──────────────────┘   └────────────────────┘
```

### 1.2 Qué corre dónde y por qué

| Dónde | Qué corre | Por qué ahí |
|---|---|---|
| **Punto de captura (edge)** | **Fase 1: nada.** Todo queda en la tarjeta SD. **Fase 2 (medio plazo):** decodificado, detección de personas y recorte de los frames buenos | En fase 1 no compensa tocar las cámaras: el plazo son 10 días, sobra margen. En fase 2 es donde sí vale la pena: sacar solo los frames útiles (≈10 % del total) reduce el viaje de datos de 365 GB a ~35 GB |
| **Local / on-prem** | Ingesta, copia desde SD, decodificado, detección, tracking, limpieza y selección de frames | Es donde está el peso: 365 GB por carrera no tiene sentido subirlos enteros a la nube. Aquí se procesa una vez y se queda solo el resultado |
| **Nube (o GPU local potente)** | Dorsal, clasificación de marca/modelo, catálogo, base de datos de resultados, interfaz de revisión humana y reentrenamiento | Son etapas con mucho menos dato de entrada (recortes, no vídeos), mucha más lógica de negocio y que necesitan escalar elásticamente según cuántas carreras haya en la semana |

La regla que aplico: **el vídeo pesado se queda cerca del disco; el dato ligero y
la lógica se van donde hay flexibilidad**. Nada de subir 365 GB a la nube para
procesarlos y volver a bajarlos.

### 1.3 Captura

**Disposición de cámaras.** Mantengo el esquema actual de **pares enfrentados** como
base, porque es lo que de verdad resuelve el problema: dos vistas del mismo
corredor desde lados opuestos multiplican la probabilidad de que al menos una
tenga el dorsal legible y el pie bien visible. Añadiría alguna **cámara individual**
en tramos donde no merece la pena duplicar (curvas largas, meta estrecha).

| Disposición | Pros | Contras |
|---|---|---|
| **Enfrentadas (pareja)** | Dos vistas del mismo corredor: dorsal y pie se refuerzan entre sí. Si una está tapada, la otra salva | Hay que sincronizarlas y asociar que son la misma persona. Duplica el volumen de vídeo en esos puntos |
| **Individual (suelta)** | Un solo flujo, sin sincronía que resolver, más barata de montar | Una sola oportunidad: si el corredor pasa de espaldas o el pie queda tapado, no hay segunda vista |

**Ajustes que pedirían a las cámaras** (todo ajustable desde el propio menú GoPro):

- **Resolución 4K a 30 fps**, sin estabilización digital agresiva: recorta bordes
  y deforma los pies, que es justo lo que nos interesa.
- **ISO máximo bajo** y exposición fija por tramo: evita el ruido nocturno/lluvia
  que rompe el OCR del dorsal.
- **FOV lineal (no súper gran angular)**: menos distorsión de barril, el dorsal no
  se deforma en los bordes.
- **Hora sincronizada** al colocarlas: es la base de la sincronía entre cámaras y
  sale gratis.
- Grabación en **tarjetas de misma capacidad** y con el clip partido en segmentos
  de ~10-15 min, para paralelizar la lectura.

**Cómo llega el vídeo al procesamiento.** Fase 1: tarjeta SD → lector USB/NAS en la
sede, con verificación de copia (checksum) antes de borrar nada. Fase 2: misma
carpeta, pero con un agente en el punto de captura que procesa y sube solo los
recortes.

### 1.4 Ingesta y decodificación

Aquí está el problema de los 365 GB. Lo que haría es lo siguiente:

1. **Nada de decodificar dos veces.** Un solo pase por el vídeo con FFmpeg que a la
   vez saca los frames que interesan y deja el resto. La mayoría de codecs no
   permiten saltar frames sin decodificar los anteriores, así que el stride se
   aplica *durante* la decodificación, no después.
2. **Stride por GOP, no por frame.** En vez de "1 de cada 5 frames" a ciegas,
   extraigo 1 de cada N grupos de imágenes clave. Barato y suficiente: a 30 fps
   necesitamos ~6 fps útiles para no perder a nadie.
3. **Paralelismo por cámara, no por frame.** Las 2 cámaras se procesan a la vez.
   Escalar aquí es lineal y no complica nada.
4. **Decodificado por hardware (NVDEC)** cuando hay GPU disponible: descarga la CPU,
   que es donde se va el tiempo real.
5. **Formato intermedio ligero** (JPEG de frame suelto o un contenedor ya
   recortado), nunca re-emitir MP4. Re-codificar 365 GB es tirar el tiempo.

La ingesta se orquesta (Prefect o Airflow, da igual) para que cada carrera sea un
job reanudable: si cae a mitad, continúa desde la cámara que faltaba.

### 1.5 Detección y seguimiento de corredores

- **Detección de personas**: un detector estándar entrenado en COCO con la clase
  `person`. No hace falta vocabulario abierto para "persona" y un modelo cerrado es
  bastante más rápido.
- **Seguimiento dentro de una cámara**: ByteTrack sobre las detecciones. En una
  cámara fija, el movimiento y la posición resuelven la mayoría de los casos sin
  necesidad de embeddings visuales caros.
- **Sincronía entre cámaras**: por tiempo de la cámara (ya sincronizadas al
  colocarlas) + zona geográfica de cada tramo. Si una pareja está enfrentada, sé
  que la misma persona aparece en ambas en una ventana de ±1 s.
- **Entre cámaras (no enfrentadas)**: aquí **no** intento un ID global perfecto. Un
  corredor entre una cámara de km 5 y otra de km 12 tiene minutos de diferencia y
  decenas de personas entre medias. Lo que sí hago es **agrupar por dorsal**: el
  dorsal es el identificador natural y robusto entre cámaras. El tracking local es
  para no perder al corredor dentro de un tramo; el dorsal es para unir tramos.

### 1.6 Limpieza: qué no es un corredor

Tres filtros en orden, del barato al caro:

1. **Filtro por zona**: lo que está fuera de la calle del recorrido (vallas,
   gradas, puntos de agua) se descarta por geometría. Corta el 60-70 % del ruido
   sin modelo.
2. **Filtro por contexto**: el detector distingue `person` de `bicycle`, `motorcycle`
   y `horse`. Voluntarios con chaleco y público se separan por **posición** (están
   fuera de calzada o parados) y, si hace falta, por una clase propia de "no
   corredor" entrenada con las pocas etiquetas que hagan falta.
3. **Duplicados**: mismo corredor visto por dos cámaras enfrentadas. Se resuelve en
   la asociación por dorsal, no aquí.

Lo que queda es lo bueno. Lo descartado se guarda marcado, no borrado: si un filtro
resulta demasiado agresivo se puede rejecutar sin repetir la decodificación.

### 1.7 Selección de los mejores frames

Por corredor y por cámara, me quedo con los frames donde **el pie se ve bien**:

- **Tamaño mínimo** del recorte de pie (que ocupe suficientes píxeles).
- **Nitidez**: varianza del Laplaciano por encima de un umbral (descarta el motion blur).
- **Ángulo**: priorizo la vista lateral, que es la que muestra el logo y el modelo.
- **Cobertura**: que la máscara del pie no esté cortada por el borde del frame.
- **Diversidad**: no 50 frames casi idénticos, sino los N mejores *distintos*. A
  mayor diversidad, mejor la votación posterior.

Salen ~5-20 frames buenos por corredor. Con eso se clasifica y se vota, en vez de
fiarse de una única instantánea.

### 1.8 Dorsal

- **OCR** (PaddleOCR o EasyOCR) sobre el recorte del **torso**, no sobre el frame
  entero: recorto la zona donde va el dorsal y agrando. Menos ruido, mucho más fiable.
- **Validación contra el listado de inscritos**: el OCR propone "12847", pero si ese
  dorsal no existe en la carrera, es un error. Esta validación es gratis y elimina
  la inmensa mayoría de falsos positivos.
- **Votación sobre los frames**: si en 12 frames sale "12847" y en 2 "12841", va el
  primero.
- Si no cuadra → **colado a revisión humana**, con las imágenes que lo generaron.

### 1.9 Zapatilla: marca y modelo

Aquí es donde la demo ya da bastante de sí, y el diseño es el que ya está probado:

1. **Recorte del pie** con la máscara, sobre **fondo neutro**. CLIP es muy sensible
   al fondo: sin esto, el asfalto o el césped mandan en la similitud.
2. **Marca por zero-shot con OpenCLIP**: comparo el recorte con el promedio de
   varios prompts por marca. Sin entrenar nada, que es lo que toca en fase 1 porque
   aún no hay datos etiquetados propios.
3. **Modelo por catálogo**: embedding de cada foto de referencia + similitud coseno.
   Umbral absoluto **y** margen sobre el segundo resultado: si el mejor y el segundo
   están casi igual de cerca, la evidencia es ambigua y se responde **"modelo no
   identificado"** en lugar de inventar.

**Y esto resuelve el requisito de los modelos nuevos.** Un modelo que no estaba en
entrenamiento no es un problema: **se añaden fotos al catálogo y ya está**, sin
reentrenar el clasificador. Un catálogo es incremental por naturaleza; un clasificador
cerrado no. Por eso descarto un clasificador entrenado como solución principal.

Cuando la empresa entre en fase con datos propios, sí merece la pena un fine-tuning
del embedding sobre fotos de carrera reales — pero como mejora, no como cuello de botella.

### 1.10 Asociación y salida estructurada

Todo lo anterior converge en **un registro por corredor**:

```json
{
  "dorsal": 12847,
  "dorsal_confianza": 0.94,
  "corredor_id": "carr-2027-03-km5-cam2-track88",
  "camaras": ["km5_cam2", "km5_cam2_opuesto"],
  "frames_buenos": 14,
  "zapatilla": {
    "marca": {"nombre": "Nike", "similitud": 0.31, "top3": [...]},
    "modelo": {"nombre": "Air Max 95", "similitud": 0.78, "top3": [...]}
  },
  "estado": "auto" | "revision" | "descartado",
  "motivo_revision": null
}
```

El contrato `null + motivo` es el mismo que usa la demo: **si no hay evidencia, el
campo sale vacío con una razón**, nunca relleno a medias. Salida en **JSON** (para el
sistema de la empresa) y **CSV** (para que lo abra cualquiera en Excel).

### 1.11 Revisión humana y mejora continua

- La cola de revisión solo recibe lo dudoso (dorsal que no cuadra, marca por debajo
  del umbral, corredor sin ningún frame bueno), **no todo**. El objetivo es que el
  humano vea un porcentaje pequeño.
- Cada decisión de revisión se guarda **con su imagen y su corrección**: es el
  dataset de entrenamiento de la siguiente vuelta.
- Ciclo: medir → ajustar umbrales → reentrenar con lo revisado → volver a medir.
  Los umbrales se recalibran con un hold-out, igual que en la demo.

---

## 2. Modelos y herramientas

| Etapa | Qué uso | Alternativa descartada | Por qué |
|---|---|---|---|
| Detección de personas | Detector estándar con clase `person` (YOLO v8/v11) | YOLOE open-vocabulary | Para "persona" no hace falta abrir vocabulario; el cerrado es más rápido |
| Detección de zapatillas | **YOLOE open-vocabulary** (bbox + máscara) | YOLO COCO; reentrenar desde cero | COCO no tiene clase "zapatilla". YOLOE ya funciona sin datos propios (probado en la demo) |
| Tracking intra-cámara | ByteTrack | Re-ID con embeddings visuales | En cámara fija el movimiento basta; el re-ID es más caro y aporta poco aquí |
| Sincronía entre cámaras | Tiempo de cámara + zona geográfica | Sincronía por hardware/PTP | Las GoPro no lo soportan; sincronizar al colocarlas sale gratis y sobra |
| Unión entre tramos | **Dorsal** como ID global | Re-ID visual global | El dorsal ya existe, es robusto y no se rompe con multitudes |
| Dorsal | OCR (PaddleOCR) sobre torso + validación contra inscritos + votación | Transformer end-to-end de extremo a extremo | Necesitaría miles de dorsales etiquetados; el OCR con validación es gratis y funciona |
| Marca | **OpenCLIP zero-shot**, prompts promediados | Clasificador entrenado | No hay datos etiquetados propios en fase 1 (probado en la demo) |
| Modelo nuevo (no visto) | **Catálogo de embeddings + similitud coseno** | Clasificador cerrado | El catálogo se amplía sin reentrenar; el clasificador no (probado en la demo) |
| Catálogo | NumPy (matriz @ vector) | FAISS | Miles de fotos, no millones. NumPy es exacto y sin dependencia |
| Búsqueda de modelo | Similitud coseno + umbral **y** margen | Top-1 siempre | Evita presentar como exacta una coincidencia ambigua |
| Orquestación | Prefect o Airflow | Scripts sueltos | Cada carrera es un job reanudable |
| Etiquetado | Label Studio | Herramienta comercial | Open source, suficiente, y ya hay flujos de exportación |
| Revisión humana | Interfaz web tipo Gradio/Streamlit | Herramienta a medida | La demo ya usa Gradio; misma pieza, otra pantalla |

---

## 3. Datos y etiquetado

**Qué hace falta**, por tipo:

| Tipo de dato | Para qué | Cuántos | Quién lo etiqueta |
|---|---|---|---|
| Fotos de zapatillas con marca + modelo | Catálogo (marca/modelo) | 3-5 fotos por modelo × los modelos que interesen | El propio equipo, con fotos de producto |
| Frames de carrera con bbox de persona | Entrenar/ajustar el detector | ~5.000-10.000 | Servicio externo de etiquetado |
| Pares corredor ↔ dorsal | Validar el OCR | ~5.000 (empiezo por los 5.000-15.000 corredores ya revisados) | Interno: es una revisión, no una anotación desde cero |
| Recortes de pie con marca/modelo | Fine-tuning del embedding (fase 2) | ~3.000-5.000 | Interno, sobre la cola de revisión |
| Zona "no corredor" (público, voluntarios) | Limpiar falsos positivos | ~2.000 | Externo, una sola vez |

**Herramienta**: Label Studio. Es open source, aguanta bbox y clasificación, y
exporta a los formatos que ya usa el resto del pipeline.

**Quién hace qué** (y esto importa para el presupuesto):

- **Externo** para lo mecánico y volumétrico: bboxes de persona, "esto es corredor
  o no". Barato, escalable, no requiere criterio.
- **Interno** para lo que requiere criterio: dorsal↔corredor, marca/modelo. Aquí un
  error se paga caro, y de todos modos hay una cola de revisión que hay que pasar
  igual.
- **El propio equipo** para el catálogo: fotos de producto de las webs de las
  marcas. Ojo con las licencias: revisar antes de uso comercial.

**Regla de validación que no se salta**: los splits son **por carrera**, nunca
mezclar frames de la misma carrera entre train y test. Si no, el modelo memoriza el
fondo y las métricas salen infladas.

---

## 4. Fases, hitos y timeline

| Fase | Duración | Qué se entrega | Dependencias | Criterio de cierre |
|---|---|---|---|---|
| **F0 · Ingesta y base** | Semana 1 | Copia SD → servidor con verificación, decodificado con stride, esquema de datos, job reanudable | Acceso a una carrera en bruto | Se procesa 1 carrera de extremo a extremo sin intervención manual y sin perder frames |
| **F1 · Personas, limpieza y frames** | Semanas 2-4 | Detección de personas, tracking por cámara, filtros de no-corredor, selección de mejores frames | F0 | Cobertura ≥ 90 % de corredores con al menos 1 frame usable; descarte de no-corredores con precisión ≥ 95 % |
| **F2 · Dorsal y zapatilla** | Mes 2 | OCR de dorsal validado, marca y modelo sobre los frames buenos, asociación, salida JSON/CSV | F1 + listado de inscritos + catálogo | Sobre un golden set anotado a mano: dorsal ≥ 85 % exacto, modelo ≥ 70 % entre los aceptados |
| **F3 · Revisión y primera carrera real** | Mes 3 | Interfaz de revisión humana, cola de dudosas, métricas automáticas, primera carrera en producción | F2 | Informe entregado en < 10 días hábiles y con < 15 % de casos en revisión humana |
| **F4 · Medio plazo: edge** | Mes 4-6 | Decodificación + detección en el punto de captura, subida de solo recortes | F3 + piloto de conectividad | Piloto validado: se reduce el volumen a subir ≥ 80 % sin bajar cobertura |
| **F5 · Otras categorías** | Continuo | Ropa, accesorios, bicis sobre el mismo pipeline | Catálogo por categoría + detector abierto | Nueva categoría en producción sin tocar las etapas previas |

### Listo a 1 mes (F0 + F1)

- Ingesta y decodificado automáticos de una carrera completa.
- Detección de corredores, limpieza de público/bicis/voluntarios y selección de los
  mejores frames por corredor.
- **Todavía sin dorsal ni zapatilla**: eso llega en F2.

### Listo a 3 meses (F0 → F3)

- **Dorsal, marca y modelo por corredor**, asociación y salida estructurada.
- Revisión humana de lo dudoso con interfaz propia.
- **Informes automáticos en < 10 días hábiles**, con métricas de cobertura y % automático.
- Base para arrancar el piloto de procesado en directo (F4).

---

## 5. Métricas y validación

### Por etapa

| Etapa | Métrica |
|---|---|
| Detección de personas | mAP@0.5 sobre golden set de carreras |
| Tracking | IDF1 / HOTA por cámara |
| Limpieza | Precisión del descarte (¿cuántos corredores buenos descarta de más?) y recall (¿cuánto ruido deja pasar?) |
| Selección de frames | Nº medio de frames buenos por corredor; % de corredores con ≥ 1 frame usable |
| Dorsal | Exactitud sobre el listado de inscritos (el dato es binario: o cuadra o no) |
| Marca | Top-1 |
| Modelo | Top-1, y **precisión entre los aceptados** (no entre todos) |

### De punta a punta

Las tres cifras que de verdad interesan a la empresa:

1. **Cobertura**: % de corredores de la carrera para los que hay algún dato.
2. **% resuelto automáticamente**: de los cubiertos, cuántos sin tocar un humano.
3. **% en revisión humana** y, sobre todo, **% de errores que pasan como buenos** —
   que es el que duele.

### Cómo validar

- **Golden set** de ~500 corredores anotado a mano, con split por carrera.
- **Hold-out por carrera**: entreno/calibro en unas, mido en otras que nunca vio.
- **Auditoría aleatoria** del 2 % de lo resuelto automáticamente, revisada a mano
  cada carrera: es lo que detecta degradaciones silenciosas.

### Cómo fijar objetivos a partir de la primera medición

No invento el objetivo de primeras: **mido primero, objetivo después**.

1. Corro el pipeline sobre el golden set → obtengo la línea de base.
2. De ahí fijo metas realistas por etapa y las subo por ciclo.

Así se hizo en la demo y funciona: el hold-out sobre las 111 fotos del catálogo dio
**70 % de acierto top-1**; añadiendo un margen mínimo entre el 1.º y el 2.º
resultado, la **precisión entre los aceptados pasó del 74 % al 89 %** (a cambio de
responder menos). Ese es exactamente el trade-off que quiero visible: menos
respuestas, mucho más fiables — y la métrica lo cuenta.

---

## 6. Tiempo de procesamiento

**Supuestos** (escenario de referencia): 6 cámaras × 3 h × 30 fps ≈ **1,9 millones de
frames** y 365 GB. GPU de gama alta en el servidor local, NVDEC disponible,
paralelismo por cámara.

| Etapa | Estimación | Notas |
|---|---|---|
| Copia SD → servidor | ~50 min | 365 GB a ~120 MB/s; paralelizable con varios lectores |
| **Decodificado + stride** | **~2-3 h** | **Cuello de botella.** No se puede saltar decodificación sin decodificar antes |
| Detección + tracking + limpieza | ~1 h | ~390.000 frames (1 de cada 5) a ~25 ms con paralelismo |
| Selección de frames | minuto | Operación sobre metadatos ya calculados |
| Dorsal + marca + modelo | ~40 min | Solo sobre los frames buenos (~5-20 por corredor), no sobre el vídeo |
| Asociación + salida | minutos | |
| **Total SD → dato final** | **~4-6 h** | Holgado respecto a los 10 días hábiles |

**El cuello de botella es la decodificación, no la inferencia.** Casi todo el tiempo
se va a leer y decodificar vídeo; los modelos son la parte rápida. Por eso las
mitigaciones van por ahí: stride durante el decodificado, NVDEC, paralelismo por
cámara y, a medio plazo, mover parte de la decodificación al punto de captura.

Incluso con este diseño, **no hace falta procesar en directo para cumplir el plazo**:
4-6 h por carrera dan margen de sobra. Procesar mientras se graba se justifica por
velocidad de negocio, no por necesidad — ver bloque 8.

---

## 7. Costes

**Supuestos explícitos**: precios orientativos de mercado, sin IVA, para una
carrera del escenario de referencia (6 cámaras, 365 GB, ~10.000 corredores).

### Inversión inicial

| Concepto | Estimación | Notas |
|---|---|---|
| Servidor con 4 GPU | 15.000 – 25.000 € | Suficiente para el pipeline completo; se escala añadiendo tarjetas |
| Almacenamiento (NAS, ~30 TB) | 3.000 – 5.000 € | Vídeo crudo + resultados; con purga de lo antiguo |
| Lector de tarjetas / estación de ingesta | 500 – 1.500 € | |
| Etiquetado inicial | 4.000 – 10.000 € | ~10.000 bboxes + pares corredor-dorsal, según proveedor |
| Licencias | 0 – 2.000 € | El stack es open source; el gasto es herramienta de etiquetado si se cobra |
| **Total aproximado** | **25.000 – 45.000 €** | Sin contar desarrollo |

### Coste recurrente por carrera

| Concepto | Estimación | Notas |
|---|---|---|
| GPU-horas | 30 – 80 € | ~4-6 h de proceso con 4 GPU |
| Almacenamiento | 10 – 20 € | 365 GB, con purga tras el informe |
| Revisión humana | 100 – 400 € | 5-15 % de los corredores a ~1 min c/u |
| Soporte / mantenimiento | 50 – 150 € | |
| **Total por carrera** | **~200 – 650 €** | |

### Supuestos de los que dependen estas cifras

- No se guarda el vídeo crudo indefinidamente (se purga tras el informe).
- La revisión humana se mantiene por debajo del 15 %; si sube, el coste se dispara
  porque es el único componente que escala con personas.
- El etiquetado inicial es una inversión única, no recurrente.

---

## 8. Escalabilidad a largo plazo

### De 20 a más de 50 carreras al año

- **Paralelizar por carrera, no por etapa.** Las carreras son independientes: el
  cuello de botella deja de ser el pipeline y pasa a ser la **capacidad de GPU en
  las semanas punta** (cuando coinciden 2-3 carreras). Ahí la nube elástica tiene
  sentido, aunque solo para el pico.
- **Catálogo y base de datos compartidos**: un solo catálogo de zapatillas sirve
  para todas las carreras.
- **Lo que no cambia**: el pipeline, las métricas, la cola de revisión. Lo que
  cambia: nº de workers y retención de datos.

### De la zapatilla a ropa y accesorios

La arquitectura ya está pensada para esto, porque el patrón es el mismo en todas las
categorías: **detectar → recortar sobre fondo neutro → embedding → buscar en
catálogo → umbral + margen → "desconocido" si no hay evidencia**.

| Se reutiliza tal cual | Hay que cambiar |
|---|---|
| Ingesta, decodificado, tracking, limpieza | Detector: abrir el vocabulario a `jersey`, `glasses`, `bicycle`... |
| Pipeline de recorte + fondo neutro | Catálogo nuevo por categoría (fotos de referencia) |
| Búsqueda por similitud + umbral/margen | Umbrales recalibrados por categoría |
| Cola de revisión humana y métricas | Posiblemente un detector específico para bicis (es un objeto, no una prenda) |
| Salida estructurada (añadiendo campos) | — |

El **detector open-vocabulary es la pieza que hace esto barato**: añadir una
categoría es añadir un *prompt* y un catálogo, no reentrenar.

**Priorización de las siguientes ampliaciones**, por (1) valor para patrocinadores,
(2) facilidad de etiquetado, (3) qué tan bien resuelve la arquitectura actual:

1. **Camisetas** → mayor valor de patrocinador, y la arquitectura encaja tal cual.
2. **Accesorios pequeños** (reloj, gafas, gorra) → valor alto, pero requieren recorte
   más fino.
3. **Bicis** → objeto grande y fácil de detectar, valor medio-alto.
4. **Otras disciplinas** (trail, ciclismo, triatlón) → se reutiliza todo; el cambio
   real es de datos y de catálogo, no de sistema.

### ¿Tiene sentido procesar en el propio punto de captura?

**Sí, pero solo para una parte.** Encaja para **decodificar y detectar personas**,
que es lo que reduce el viaje de datos de 365 GB a ~35 GB. **No encaja** para la
clasificación de zapatilla ni el OCR de dorsal en fase 1: necesitan GPU potente,
catálogo actualizado y lógica de negocio que conviene centralizar.

La pregunta de cuándo dar el paso se responde con un **piloto** que valide:

- **Conectividad**: ¿hay enlaces fiables en el recorrido? Si no hay, el edge no sube nada.
- **Latencia**: ¿mejora de verdad el plazo de entrega?
- **Fiabilidad**: ¿qué pasa si un punto de captura se cae? Tiene que ser reanudable.
- **Coste**: ¿el ahorro de ancho de banda y nube compensa el hardware en cada punto?

**Qué justificaría el paso**: que el informe baje de días a horas *y* que se pueda
vender el dato antes de que acabe la carrera. Si solo es "un poco más rápido" y el
plazo de 10 días ya se cumple con holgura, no compensa el coste ni el riesgo.

---

## 9. Riesgos

| Riesgo | Impacto | Mitigación |
|---|---|---|
| **Dorsal ilegible o tapado** (llevado en la mochila, doblado, sudado) | Alto: sin dorsal no hay asociación | Votación sobre varios frames + validación contra el listado de inscritos + segunda vista de la cámara enfrentada. Lo que siga sin cuadrar → revisión humana, y nunca se inventa un número |
| **Modelo de zapatilla fuera del catálogo** | Medio: no se identifica | El diseño ya lo contempla: se responde "desconocido" con su motivo y se dan de alta fotos del modelo nuevo en el catálogo **sin reentrenar**. Es un flujo de minutos |
| **El volumen y la decodificación disparan el coste** | Alto: a 50 carreras/año se nota | Stride durante el decodificado, NVDEC, paralelismo por cámara, purga de vídeo crudo y, a medio plazo, decodificado en el punto de captura |
| **Sincronía entre cámaras imprecisa** | Medio: se pierde la asociación entre vistas | Sincronizar al colocarlas + resolver por ventana temporal y zona geográfica + dorsal como identificador global, que no depende de la sincronía |
| **Falsa confianza en el modelo automático** | Alto: un dato malo a un cliente es peor que un hueco | Umbrales con margen, contrato `null + motivo`, auditoría aleatoria del 2 % y métrica de "errores que pasan como buenos" siempre a la vista |

---

## 10. Equipo y papel del candidato

### Lo que haría yo

- Arquitectura del pipeline y decisiones de qué corre dónde.
- Los modelos: detección, seguimiento, dorsal, marca y modelo.
- Métricas, validación y calibración de umbrales.
- Integración de la revisión humana y el ciclo de mejora continua.
- El piloto de procesado en directo (F4).

### Lo que necesitaría de la empresa

- Acceso al vídeo en bruto de al menos una carrera, ya en la primera semana.
- El **listado de inscritos con dorsales**: es lo que hace viable el OCR, y no hay
  forma de trabajar sin él.
- Un **catálogo de producto** de las marcas que interesen.
- Presupuesto de etiquetado y un proveedor.
- **Una carrera piloto** con margen para equivocarse.
- Tiempo de un responsable de producto para definir qué es "un buen resultado".

### Perfiles y servicios externos

| Perfil | Cuándo |
|---|---|
| Servicio de etiquetado | F1, para las bboxes de persona |
| DevOps / infra a media jornada | F0 y F4, para el servidor y el edge |
| Revisor interno de dorsales | F2 en adelante (medio jornada durante las carreras) |
| Especialista en datos / backend | F3, para la interfaz de revisión y la BD de resultados |

**No haría falta** un equipo grande de ML: el diseño apuesta por modelos
preentrenados, catálogos y umbrales bien calibrados antes que por entrenar desde
cero. Eso mantiene el equipo pequeño y el sistema mantenible.

---

## Anexo — cómo encaja la demo

La demo de este repo valida justo la parte que la empresa tiene más dudas: ¿se puede
sacar marca y modelo de una zapatilla sin entrenar? **Sí, con los matices que pone.**

| Bloque | Qué ya hace la demo | Qué falta |
|---|---|---|
| Detección | YOLOE open-vocab detecta zapatillas con bbox + máscara, sin duplicados | Detección de **personas** y tracking |
| Marca | OpenCLIP zero-shot con prompts promediados + umbral | Fine-tuning con fotos de carrera |
| Modelo | Catálogo por similitud coseno con umbral **y** margen | Ampliar catálogo; añadir fotos de producto de más marcas |
| Modelos nuevos | **Funciona ya**: añadir fotos al catálogo, sin reentrenar | — |
| Vídeo | Procesado por stride, timestamps correctos, nunca carga el vídeo entero | Multi-cámara, sincronía, limpieza |
| Salida | JSON/CSV con el contrato `null + motivo` | Registro unificado por corredor con dorsal |
| Métricas | Hold-out con calibración real (70 % top-1; margen 0,05 → 89 % de precisión) | Métricas de punta a punta y cobertura |
| Revisión humana | — | Cola de dudosas, interfaz y ciclo de mejora |
| Dorsal, limpieza, asociación | — | **Todo** |

**Decisiones de la demo que reutilizo tal cual** en la propuesta:

- Recorte sobre **fondo neutro** con máscara — sin esto CLIP clasifica el asfalto.
- **Umbrales con margen**: si el mejor y el segundo están casi igual de cerca, no se
  responde. Eso es lo que separa un sistema fiable de uno que improvisa.
- **Nada de inventar**: `null` + motivo cuando no hay evidencia.
- **Modelos en singleton**, `pipeline.run()` como única puerta de entrada: sustituir
  un modelo no toca el resto. Eso mismo hago con las etapas nuevas.
- **Catálogo en vez de clasificador** para poder añadir modelos nuevos sin reentrenar.

**Lo que la demo no cubre y la propuesta añade**: corredores, dorsal, multi-cámara,
seguimiento, limpieza, selección de frames de pies, asociación y revisión humana.

---

### Cómo arrancar la demo

```bash
uv sync                 # instalar dependencias
uv run python app.py    # abre http://127.0.0.1:7860
```

Tres pestañas (fotografía, vídeo y webcam), tests con `uv run pytest -q`.
Detalles, calibración y licencias en [`docs/DEMO.md`](docs/DEMO.md).

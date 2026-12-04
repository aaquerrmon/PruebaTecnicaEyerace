"""Interfaz Gradio de la demo EYERACE.

Tres pestañas, una por fuente de datos. Todos los handlers delegan en
`sneaker_demo.pipeline`, de modo que la UI no contiene lógica de visión:
sustituir el detector o el clasificador no toca este archivo.

Decisiones de concurrencia:
- Los modelos viven en singletons con lock (detector.py / classifier.py):
  Gradio ejecuta handlers en varios hilos y cargar pesos dos veces duplicaría
  el uso de VRAM.
- La webcam usa `streaming=True` con un temporizador: la inferencia ocurre en
  el hilo del evento de Gradio pero solo a ~WEBCAM_FPS, de modo que la interfaz
  responde mientras se procesa.
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import gradio as gr
import numpy as np

from sneaker_demo import pipeline, video_processor
from sneaker_demo.config import CONFIG

TAB_TITLE_PHOTO = "📷 Fotografía"
TAB_TITLE_VIDEO = "🎬 Vídeo"
TAB_TITLE_WEBCAM = "🎥 Webcam"


def _fmt_brand(det) -> str:
    return det.brand.name or "Desconocida"


def _fmt_model(det) -> str:
    return det.model.name or "Modelo no identificado"


def _matches_md(det) -> str:
    """Top-3 del catálogo + motivos de no-identificación para una detección."""
    if not det.model.top_matches:
        return f"Sin coincidencias en el catálogo. {det.model.reason or ''}".strip()
    lines = [f"**Top {len(det.model.top_matches)} en el catálogo:**"]
    for m in det.model.top_matches:
        lines.append(f"- {m['brand']} {m['model']}: {m['similarity']:.3f}")
    if det.model.reason:
        lines.append(f"_Modelo: {det.model.reason}._")
    if det.brand.reason:
        lines.append(f"_Marca: {det.brand.reason}._")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Pestaña 1: fotografía
# --------------------------------------------------------------------------
def analyze_photo(image: np.ndarray | None, conf: float):
    if image is None:
        return None, "Sube una fotografía.", "", "", 0, "", ""
    pred, raw = pipeline.run(image, conf=conf)
    annotated = pipeline.annotate(image, raw, pred)
    n = len(pred.detections)
    if n == 0:
        return (
            annotated,
            "0 zapatillas detectadas con umbral "
            f"{conf:.2f}. Prueba a bajar el umbral de confianza.",
            "—",
            "—",
            0,
            "—",
            pred.to_json(),
        )
    first = pred.detections[0]
    summary = f"{n} zapatilla(s) detectada(s). Top 3 marcas: " + ", ".join(
        f"{r['brand']} ({r['similarity']:.2f})" for r in first.brand.ranked[:3]
    )
    return (
        annotated,
        summary,
        _fmt_brand(first),
        _fmt_model(first),
        n,
        _matches_md(first),
        pred.to_json(),
    )


# --------------------------------------------------------------------------
# Pestaña 2: vídeo
# --------------------------------------------------------------------------
def analyze_video(video_path: str | None, conf: float, stride: int):
    if not video_path:
        return None, None, "Sube un vídeo (MP4/MOV/AVI).", ""
    try:
        out_path, json_path, summary = video_processor.process_video(
            Path(video_path), conf=conf, frame_stride=max(1, int(stride))
        )
    except ValueError as exc:
        return None, None, str(exc), ""

    lines = [
        f"- Fuente: {summary['source']}",
        f"- FPS originales: {summary['fps']}",
        f"- Fotogramas totales: {summary['total_frames']}",
        f"- Fotogramas procesados: {summary['processed_frames']} "
        f"(1 de cada {summary['frame_stride']})",
        f"- Detecciones registradas: {summary['detections']}",
    ]
    return out_path, json_path, "\n".join(lines), Path(json_path).read_text(
        encoding="utf-8"
    )


# --------------------------------------------------------------------------
# Pestaña 3: webcam
# --------------------------------------------------------------------------
_webcam_state = {"last": 0.0, "infer_ms": 0.0, "fps": 0.0}
_webcam_last_labels = "—"


def webcam_frame(image: np.ndarray | None, conf: float):
    """Recibe un frame de la webcam y devuelve el anotado + métricas.

    Throttling manual: Gradio emite frames tan rápido como puede; limitar a
    WEBCAM_FPS evita encolar inferencias que nunca llegarán a tiempo.
    """
    global _webcam_last_labels
    if image is None:
        return None, "Esperando permiso de cámara…", "—", ""

    now = time.perf_counter()
    min_interval = 1.0 / max(CONFIG.webcam_fps, 0.1)
    if now - _webcam_state["last"] < min_interval:
        # Frame descartado: se reutiliza la última inferencia (sin cola).
        return image, _metrics_text(), _webcam_last_labels, ""
    _webcam_state["last"] = now

    pred, raw = pipeline.run(image, conf=conf)
    annotated = pipeline.annotate(image, raw, pred)
    _webcam_state["infer_ms"] = pred.elapsed_ms
    # El FPS solo se actualiza en inferencias normales: la primera incluye la
    # carga de pesos (~8 s) y hundiría la media durante un buen rato.
    if pred.elapsed_ms < 2000:
        instant = 1000.0 / max(pred.elapsed_ms, 1e-3)
        # Media móvil suave: sin ella el número salta a cada frame.
        _webcam_state["fps"] = (
            instant
            if not _webcam_state["fps"]
            else 0.8 * _webcam_state["fps"] + 0.2 * instant
        )

    if pred.detections:
        _webcam_last_labels = "; ".join(
            f"#{d.shoe_id} {_fmt_brand(d)} / {_fmt_model(d)} "
            f"({d.detection_confidence:.2f})"
            for d in pred.detections
        )
    else:
        _webcam_last_labels = "Sin zapatillas en el encuadre."

    return annotated, _metrics_text(), _webcam_last_labels, pred.to_json()


def _metrics_text() -> str:
    return (
        f"Inferencia: {_webcam_state['infer_ms']:.0f} ms · "
        f"FPS aprox.: {_webcam_state['fps']:.1f}"
    )


# --------------------------------------------------------------------------
# Construcción de la UI
# --------------------------------------------------------------------------
def build_demo() -> gr.Blocks:
    with gr.Blocks(title="EYERACE · Detección de zapatillas") as demo:
        gr.Markdown(
            "# EYERACE — Detección e identificación de zapatillas\n"
            "Detector **YOLOE-26** (open-vocabulary) + marca **OpenCLIP zero-shot** "
            "+ búsqueda de modelo por **similitud visual** en catálogo local."
        )

        with gr.Tab(TAB_TITLE_PHOTO):
            with gr.Row():
                with gr.Column():
                    photo_in = gr.Image(
                        label="Fotografía", type="numpy", sources=["upload"]
                    )
                    photo_conf = gr.Slider(
                        0.05, 0.9, value=CONFIG.conf_threshold, step=0.05,
                        label="Umbral de confianza",
                    )
                    photo_btn = gr.Button("Analizar", variant="primary")
                with gr.Column():
                    photo_out = gr.Image(label="Detecciones", type="numpy")
                    photo_n = gr.Number(label="Zapatillas detectadas", value=0)
                    photo_brand = gr.Textbox(label="Marca estimada")
                    photo_model = gr.Textbox(label="Modelo identificado")
                    photo_summary = gr.Markdown()
                    photo_matches = gr.Markdown(label="Catálogo")
            photo_json = gr.Code(label="Resultado JSON", language="json")
            photo_btn.click(
                analyze_photo,
                inputs=[photo_in, photo_conf],
                outputs=[
                    photo_out, photo_summary, photo_brand, photo_model,
                    photo_n, photo_matches, photo_json,
                ],
            )

        with gr.Tab(TAB_TITLE_VIDEO):
            with gr.Row():
                with gr.Column():
                    video_in = gr.Video(label="Vídeo (MP4 / MOV / AVI)")
                    video_conf = gr.Slider(
                        0.05, 0.9, value=CONFIG.conf_threshold, step=0.05,
                        label="Umbral de confianza",
                    )
                    video_stride = gr.Slider(
                        1, 15, value=CONFIG.frame_stride, step=1,
                        label="Procesar 1 de cada N fotogramas",
                    )
                    video_btn = gr.Button("Procesar vídeo", variant="primary")
                with gr.Column():
                    video_out = gr.Video(label="Vídeo anotado")
                    video_summary = gr.Markdown()
            video_json_file = gr.File(label="Descargar JSON de resultados")
            video_json_view = gr.Code(label="Contenido del JSON", language="json")
            video_btn.click(
                analyze_video,
                inputs=[video_in, video_conf, video_stride],
                outputs=[video_out, video_json_file, video_summary, video_json_view],
            )

        with gr.Tab(TAB_TITLE_WEBCAM):
            gr.Markdown(
                "Concede permiso a la cámara en el navegador. Se procesa a "
                f"~{CONFIG.webcam_fps:.0f} FPS; el resto de frames se muestran sin "
                "inferencia para no bloquear la interfaz."
            )
            with gr.Row():
                with gr.Column():
                    cam_in = gr.Image(
                        label="Webcam", type="numpy", sources=["webcam"],
                        streaming=True,
                    )
                    cam_conf = gr.Slider(
                        0.05, 0.9, value=CONFIG.conf_threshold, step=0.05,
                        label="Umbral de confianza",
                    )
                with gr.Column():
                    cam_out = gr.Image(label="Detecciones", type="numpy")
                    cam_metrics = gr.Textbox(label="Métricas")
                    cam_labels = gr.Textbox(label="Predicciones")
            cam_json = gr.Code(label="Último resultado JSON", language="json")
            cam_in.stream(
                webcam_frame,
                inputs=[cam_in, cam_conf],
                outputs=[cam_out, cam_metrics, cam_labels, cam_json],
            )

    return demo


if __name__ == "__main__":
    CONFIG.outputs_dir.mkdir(parents=True, exist_ok=True)
    build_demo().launch()

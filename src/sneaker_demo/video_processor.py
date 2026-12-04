"""Procesamiento de vídeo con OpenCV, frame a frame.

Decisiones:
- Lectura secuencial con `cap.read()` y escritura inmediata en el VideoWriter:
  nunca se carga el vídeo completo en memoria (un MP4 de minutos no cabe en
  RAM de forma razonable).
- 1 de cada N fotogramas: a 30 FPS procesar todo es innecesario para una demo
  y multiplica el coste por 5. Los fotogramas no procesados se copian tal cual
  para que el vídeo de salida conserve la duración y el timestamp originales.
- Los timestamps se calculan con `frame_idx / fps` (tiempo original real), no
  con el tiempo de proceso, para que el JSON sea comparable con el vídeo.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from . import pipeline
from .config import CONFIG


def process_video(
    src: Path,
    out_dir: Path | None = None,
    frame_stride: int | None = None,
    conf: float | None = None,
) -> tuple[Path, Path, dict]:
    """Procesa un vídeo y devuelve (vídeo_anotado, json, resumen).

    Lanza ValueError si el archivo no se puede abrir (formato no soportado).
    """
    stride = frame_stride or CONFIG.frame_stride
    out_dir = out_dir or CONFIG.outputs_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise ValueError(f"No se pudo abrir el vídeo: {src.name}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    out_path = out_dir / f"{src.stem}_anotado.mp4"
    writer = cv2.VideoWriter(
        str(out_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h)
    )
    if not writer.isOpened():
        cap.release()
        raise ValueError("No se pudo crear el vídeo de salida (códec mp4v).")

    detections_json: list[dict] = []
    frames_processed = 0
    idx = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            timestamp = idx / fps
            if idx % stride == 0:
                pred, raw = pipeline.run(frame, conf=conf, timestamp=timestamp)
                annotated = pipeline.annotate(frame, raw, pred)
                frames_processed += 1
                for d in pred.detections:
                    record = d.__dict__.copy()
                    record["frame"] = idx
                    detections_json.append(record)
            else:
                annotated = frame  # fotograma no procesado: copia directa
            writer.write(annotated)
            idx += 1
    finally:
        cap.release()
        writer.release()

    summary = {
        "source": src.name,
        "output": out_path.name,
        "fps": round(fps, 3),
        "total_frames": idx,
        "processed_frames": frames_processed,
        "frame_stride": stride,
        "detections": len(detections_json),
    }
    json_path = out_dir / f"{src.stem}_resultados.json"
    json_path.write_text(
        json.dumps(
            {"summary": summary, "detections": detections_json},
            ensure_ascii=False,
            indent=2,
            default=lambda o: o.__dict__ if hasattr(o, "__dict__") else str(o),
        ),
        encoding="utf-8",
    )
    return out_path, json_path, summary

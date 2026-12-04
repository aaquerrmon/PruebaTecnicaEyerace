"""Clasificación de marca (zero-shot con OpenCLIP) y preprocesamiento del recorte.

Decisiones:
- OpenCLIP ViT-B/32 LAION en lugar de un clasificador entrenado: no hay datos
  etiquetados de EYERACE y queremos cero entrenamiento en esta fase.
- Varios prompts por marca promediados: un solo prompt sesga la estimación
  hacia esa concreta frase; promediar robusta a la redacción.
- La similitud coseno NO se presenta como probabilidad: es una puntuación de
  similitud. Por debajo del umbral, la marca es 'Desconocida'.
- Recorte con fondo neutro y máscara: CLIP es muy sensible al fondo; sin esto,
  el fondo (césped, asfalto, ropa) domina la similitud.
"""

from __future__ import annotations

import threading

import cv2
import numpy as np

from .config import CONFIG

# 17 marcas solicitadas. Los prompts cubren planos distintos (lateral, cenital,
# primer plano) para que el embedding promedio represente la marca, no un bodegón.
BRAND_PROMPTS: dict[str, list[str]] = {
    "Nike": [
        "A photograph of a Nike running shoe.",
        "A close-up of a Nike sports sneaker.",
        "A side view of a Nike athletic shoe.",
    ],
    "Adidas": [
        "A photograph of an Adidas running shoe.",
        "A close-up of an Adidas sports sneaker.",
        "A side view of an Adidas athletic shoe.",
    ],
    "ASICS": [
        "A side view of an ASICS running shoe.",
        "A photograph of an ASICS sports sneaker.",
        "A close-up of an ASICS athletic shoe.",
    ],
    "New Balance": [
        "A photograph of a New Balance running shoe.",
        "A side view of a New Balance sports sneaker.",
        "A close-up of a New Balance athletic shoe.",
    ],
    "Saucony": [
        "A photograph of a Saucony running shoe.",
        "A side view of a Saucony sports sneaker.",
        "A close-up of a Saucony athletic shoe.",
    ],
    "Brooks": [
        "A photograph of a Brooks running shoe.",
        "A side view of a Brooks sports sneaker.",
        "A close-up of a Brooks athletic shoe.",
    ],
    "Hoka": [
        "A photograph of a Hoka running shoe.",
        "A side view of a Hoka sports sneaker.",
        "A close-up of a Hoka chunky athletic shoe.",
    ],
    "Puma": [
        "A photograph of a Puma running shoe.",
        "A side view of a Puma sports sneaker.",
        "A close-up of a Puma athletic shoe.",
    ],
    "Mizuno": [
        "A photograph of a Mizuno running shoe.",
        "A side view of a Mizuno sports sneaker.",
        "A close-up of a Mizuno athletic shoe.",
    ],
    "On Running": [
        "A photograph of an On Running cloud shoe.",
        "A side view of an On Running sports sneaker.",
        "A close-up of an On athletic shoe.",
    ],
    "Salomon": [
        "A photograph of a Salomon trail running shoe.",
        "A side view of a Salomon sports sneaker.",
        "A close-up of a Salomon athletic shoe.",
    ],
    "Altra": [
        "A photograph of an Altra running shoe with wide toe box.",
        "A side view of an Altra sports sneaker.",
        "A close-up of an Altra athletic shoe.",
    ],
    "Reebok": [
        "A photograph of a Reebok running shoe.",
        "A side view of a Reebok sports sneaker.",
        "A close-up of a Reebok athletic shoe.",
    ],
    "Skechers": [
        "A photograph of a Skechers running shoe.",
        "A side view of a Skechers sports sneaker.",
        "A close-up of a Skechers athletic shoe.",
    ],
    "Under Armour": [
        "An Under Armour running shoe photograph.",
        "A side view of an Under Armour sports sneaker.",
        "A close-up of an Under Armour athletic shoe.",
    ],
    "Joma": [
        "A photograph of a Joma running shoe.",
        "A side view of a Joma sports sneaker.",
        "A close-up of a Joma athletic shoe.",
    ],
    "Merrell": [
        "A photograph of a Merrell running shoe.",
        "A side view of a Merrell sports sneaker.",
        "A close-up of a Merrell athletic shoe.",
    ],
}

_lock = threading.Lock()
_model = None
_preprocess = None
_tokenizer = None
_brand_matrix: np.ndarray | None = None  # (n_marcas, dim) embeddings promediados


def _get_clip():
    """Singleton de OpenCLIP: se carga una vez (los pesos ~600 MB)."""
    global _model, _preprocess, _tokenizer, _brand_matrix
    with _lock:
        if _model is None:
            import open_clip

            _model, _, _preprocess = open_clip.create_model_and_transforms(
                "ViT-B-32", pretrained="laion2b_s34b_b79k"
            )
            _model.eval()
            _tokenizer = open_clip.get_tokenizer("ViT-B-32")
            _brand_matrix = _build_brand_matrix()
        return _model, _preprocess, _tokenizer


def _build_brand_matrix() -> np.ndarray:
    """Embedding promedio de los prompts de cada marca (una fila por marca)."""
    import torch

    assert _model is not None and _tokenizer is not None
    rows = []
    with torch.no_grad():
        for brand, prompts in BRAND_PROMPTS.items():
            text = _model.encode_text(_tokenizer(prompts))
            text = text / text.norm(dim=-1, keepdim=True)
            rows.append(text.mean(dim=0))
        mat = torch.stack(rows)
        mat = mat / mat.norm(dim=-1, keepdim=True)
    return mat.cpu().numpy()


def embed_image(image_rgb: np.ndarray) -> np.ndarray:
    """Embedding visual normalizado de una imagen RGB uint8."""
    import torch

    model, preprocess, _ = _get_clip()
    from PIL import Image

    tensor = preprocess(Image.fromarray(image_rgb))
    with torch.no_grad():
        feat = model.encode_image(tensor.unsqueeze(0))
        feat = feat / feat.norm(dim=-1, keepdim=True)
    return feat.cpu().numpy().reshape(-1)


def classify_brand(image_rgb: np.ndarray) -> tuple[str | None, float, list[dict]]:
    """Zero-shot de marca.

    Devuelve (marca_o_None, similitud, ranking). `None` si la similitud máxima
    está por debajo del umbral: sin evidencia suficiente, no se etiqueta.
    """
    _get_clip()  # garantiza que la matriz de marcas esté construida
    assert _brand_matrix is not None
    emb = embed_image(image_rgb)
    mat = _brand_matrix
    sims = mat @ emb
    order = np.argsort(sims)[::-1]
    names = list(BRAND_PROMPTS.keys())
    ranked = [{"brand": names[i], "similarity": float(sims[i])} for i in order[:5]]
    best = ranked[0]
    if best["similarity"] < CONFIG.brand_min_similarity:
        return None, best["similarity"], ranked
    return best["brand"], best["similarity"], ranked


def crop_shoe(
    image_bgr: np.ndarray, bbox: list[int], mask: np.ndarray | None
) -> np.ndarray | None:
    """Recorta la zapatilla con margen y sustituye el fondo por gris neutro.

    Devuelve None si el recorte queda demasiado pequeño (mejor nada que un
    recorte basura que arruine la clasificación).
    """
    h, w = image_bgr.shape[:2]
    x1, y1, x2, y2 = bbox
    mx = int((x2 - x1) * CONFIG.crop_margin)
    my = int((y2 - y1) * CONFIG.crop_margin)
    x1, y1 = max(0, x1 - mx), max(0, y1 - my)
    x2, y2 = min(w, x2 + mx), min(h, y2 + my)

    crop = image_bgr[y1:y2, x1:x2]
    if crop.size == 0 or min(crop.shape[:2]) < CONFIG.min_crop_side:
        return None

    if mask is not None:
        m = mask[y1:y2, x1:x2]
        # Fondo neutro (127): CLIP no ve el césped/asfalto, solo la zapatilla.
        # El dtype debe ser el del crop: sin él np.where promociona a int32 y
        # cvtColor falla por profundidad no soportada.
        neutral = np.array([127, 127, 127], dtype=crop.dtype)
        crop = np.where(m[..., None].astype(bool), crop, neutral)

    return cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)

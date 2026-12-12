import hashlib
import logging
import os
import threading
from typing import Any, List, Optional

import numpy as np

logger = logging.getLogger("TAS_SARA_ENCODER")

VECTOR_SIZE = 384
DEFAULT_MODEL_NAME = "all-MiniLM-L6-v2"

# Mantido para compatibilidade de inspeção/monkeypatch; nunca carregado no import time.
MODEL: Optional[Any] = None


def _should_load_local_model() -> bool:
    return os.getenv("SARA_LOAD_LOCAL_MODEL", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


class SaraEncoder:
    def __init__(self, model_name: Optional[str] = None) -> None:
        self.model_name = model_name or os.getenv("SARA_MODEL_NAME", DEFAULT_MODEL_NAME)
        self._model: Optional[Any] = None
        self._load_attempted: bool = False
        self._lock = threading.Lock()

    def _get_model(self) -> Optional[Any]:
        global MODEL

        if MODEL is not None:
            return MODEL
        if self._model is not None:
            return self._model
        if not _should_load_local_model() or self._load_attempted:
            return None

        with self._lock:
            if MODEL is not None:
                return MODEL
            if self._model is not None:
                return self._model
            if not _should_load_local_model() or self._load_attempted:
                return None

            self._load_attempted = True
            try:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name)
                MODEL = self._model
                logger.info("✅ [SARA] Modelo de IA '%s' carregado sob demanda.", self.model_name)
            except Exception as exc:
                logger.warning(
                    "⚠️ [SARA] Falha ao carregar modelo local '%s' (%s). Usando fallback determinístico.",
                    self.model_name,
                    exc,
                )
                self._model = None

        return self._model

    def _deterministic_vector(self, text: str) -> List[float]:
        seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16) % (2**32)
        rng = np.random.default_rng(seed)
        return rng.random(VECTOR_SIZE).astype(float).tolist()

    def encode(self, text: str) -> List[float]:
        payload = (text or "").strip()
        if payload:
            model = self._get_model()
            if model is not None:
                try:
                    encoded = model.encode(payload)
                    return encoded.tolist() if hasattr(encoded, "tolist") else [float(x) for x in encoded]
                except Exception as exc:
                    logger.warning("⚠️ [SARA] Erro ao codificar com modelo local (%s). Usando fallback.", exc)
        return self._deterministic_vector(payload or "SARA_FALLBACK")


sara_encoder = SaraEncoder()


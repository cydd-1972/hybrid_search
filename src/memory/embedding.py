from __future__ import annotations

from typing import Sequence

import numpy as np
from openai import OpenAI

from .config import Settings


class EmbeddingClient:
    """OpenAI-compatible embedding client (Add / Search share the same model)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = OpenAI(
            api_key=settings.embedding_api_key,
            base_url=settings.embedding_api_base,
        )
        self.model = settings.embedding_model
        self.dimensions = settings.embedding_dimensions

    def embed(self, text: str) -> np.ndarray:
        vectors = self.embed_batch([text])
        return vectors[0]

    def embed_batch(self, texts: Sequence[str], batch_size: int = 16) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)

        all_vecs: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            chunk = list(texts[start : start + batch_size])
            kwargs = {
                "model": self.model,
                "input": chunk,
            }
            # Some providers accept dimensions; ignore if unsupported at call site.
            if self.dimensions:
                kwargs["dimensions"] = self.dimensions
            try:
                resp = self._client.embeddings.create(**kwargs)
            except Exception:
                kwargs.pop("dimensions", None)
                resp = self._client.embeddings.create(**kwargs)

            ordered = sorted(resp.data, key=lambda x: x.index)
            all_vecs.extend([item.embedding for item in ordered])

        arr = np.asarray(all_vecs, dtype=np.float32)
        # L2-normalize so cosine = dot product
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms = np.clip(norms, 1e-12, None)
        return arr / norms

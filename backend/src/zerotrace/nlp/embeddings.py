"""Embeddings with an offline default and an optional downloaded model (TRD D8, plan decision 4).

Default: TF-IDF (word + char n-grams) -> TruncatedSVD -> L2 norm, fitted on the background
corpus. It needs no download and is deterministic. `bge-small-en-v1.5` is used only when
requested (ZT_EMBEDDING=bge) AND sentence-transformers plus the model files are already present;
otherwise the provider falls back to the default and records why.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import joblib
import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import FeatureUnion

from zerotrace import config

DIM = 128
BGE_NAME = "BAAI/bge-small-en-v1.5"


class EmbeddingProvider:
    version: str
    dim: int
    fallback_reason: str | None = None

    def embed(self, texts: list[str]) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError


class TfidfSvdProvider(EmbeddingProvider):
    def __init__(self, dim: int = DIM, seed: int = 42):
        self.dim, self.seed = dim, seed
        self.union = FeatureUnion([
            ("w", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)),
            ("c", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                                  min_df=2)),
        ])
        self.svd: TruncatedSVD | None = None
        self.version = "tfidf-svd-unfitted"

    def fit(self, texts: list[str]) -> TfidfSvdProvider:
        x = self.union.fit_transform(texts)
        n_comp = max(2, min(self.dim, x.shape[1] - 1, x.shape[0] - 1))
        self.svd = TruncatedSVD(n_components=n_comp, random_state=self.seed).fit(x)
        digest = hashlib.sha1("\n".join(sorted(set(texts))).encode()).hexdigest()[:8]
        self.dim = n_comp
        self.version = f"tfidf-svd{n_comp}-{len(texts)}-{digest}"
        return self

    def embed(self, texts: list[str]) -> np.ndarray:
        if self.svd is None:
            raise RuntimeError("embedding model is not fitted")
        z = self.svd.transform(self.union.transform(texts))
        norm = np.linalg.norm(z, axis=1, keepdims=True)
        norm[norm == 0] = 1.0
        return (z / norm).astype(np.float32)

    def save(self, directory: Path | None = None) -> Path:
        d = Path(directory or config.DATA_DIR / "models")
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"embedding_{self.version}.joblib"
        joblib.dump(self, path)
        return path

    @staticmethod
    def load(path: Path) -> TfidfSvdProvider:
        return joblib.load(path)


class BgeProvider(EmbeddingProvider):
    """Used only if the model is already on disk. Raises on any problem so callers can fall back."""

    def __init__(self):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.model = SentenceTransformer(BGE_NAME, local_files_only=True)
        self.dim = int(self.model.get_sentence_embedding_dimension())
        self.version = f"bge-small-en-v1.5-{self.dim}"

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)


def try_bge() -> tuple[EmbeddingProvider | None, str | None]:
    """Return (provider, None) or (None, reason). Never downloads anything."""
    try:
        return BgeProvider(), None
    except Exception as exc:  # missing package, missing local model, any load error
        return None, f"bge unavailable ({type(exc).__name__}: {exc})"[:300]


def build_provider(corpus: list[str], prefer: str | None = None) -> EmbeddingProvider:
    """Pick the provider. 'bge' falls back to TF-IDF+SVD with `fallback_reason` set."""
    prefer = (prefer or os.environ.get("ZT_EMBEDDING", "tfidf")).lower()
    reason = None
    if prefer == "bge":
        prov, reason = try_bge()
        if prov is not None:
            return prov
    prov = TfidfSvdProvider().fit(corpus)
    prov.fallback_reason = reason
    return prov

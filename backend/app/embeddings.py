import math
import os
from collections.abc import Sequence

from .ollama import OllamaClient, OllamaResponseError, OllamaUnavailable

EMBEDDING_DIMENSION = 768


class EmbeddingModelMissing(OllamaUnavailable):
    pass


def _tagged(model: str) -> str:
    return model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"


def model_aliases(model: str) -> tuple[str, ...]:
    tagged = _tagged(model)
    if tagged.endswith(":latest"):
        return tagged, tagged.removesuffix(":latest")
    return (tagged,)


def _is_finite_number(value: object) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


class OllamaEmbeddingService(OllamaClient):
    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            raise ValueError("At least one text is required.")

        embeddings = []
        batch_size = 4
        async with self.session() as client:
            payload = await self.request_json(client, "GET", "/api/tags")
            models = payload.get("models") if isinstance(payload, dict) else None
            if not isinstance(models, list):
                raise OllamaResponseError
            names = set()
            for entry in models:
                if not isinstance(entry, dict):
                    raise OllamaResponseError
                name = entry.get("name") or entry.get("model")
                if not isinstance(name, str) or not name:
                    raise OllamaResponseError
                names.add(_tagged(name))
            if _tagged(self.model) not in names:
                raise EmbeddingModelMissing

            for start in range(0, len(texts), batch_size):
                batch = list(texts[start : start + batch_size])
                payload = await self.request_json(
                    client,
                    "POST",
                    "/api/embed",
                    json={"model": self.model, "input": batch, "truncate": False},
                )
                vectors = payload.get("embeddings") if isinstance(payload, dict) else None
                if not isinstance(vectors, list) or len(vectors) != len(batch):
                    raise OllamaResponseError
                for vector in vectors:
                    if not isinstance(vector, list) or len(vector) != EMBEDDING_DIMENSION:
                        raise OllamaResponseError
                    if not all(_is_finite_number(value) for value in vector) or not any(vector):
                        raise OllamaResponseError
                    embeddings.append(vector)
        return embeddings


def get_embedding_service() -> OllamaEmbeddingService:
    return OllamaEmbeddingService.from_env(os.getenv("OLLAMA_EMBEDDING_MODEL", "embeddinggemma"))

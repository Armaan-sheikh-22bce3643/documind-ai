from asyncio import timeout
import json as json_codec
import os
from typing import Self

import httpx

MAX_MODEL_RESPONSE_BYTES = 512 * 1024
MAX_GENERATED_CHARS = 16_000


class OllamaUnavailable(Exception):
    pass


class OllamaTimeout(Exception):
    pass


class OllamaResponseError(Exception):
    pass


class OllamaClient:
    def __init__(self, base_url: str, model: str, timeout_seconds: float) -> None:
        url = httpx.URL(base_url)
        allowed_hosts = {"127.0.0.1", "localhost", "::1"}
        if os.getenv("DOCUMIND_OLLAMA_DOCKER_HOST") == "1":
            allowed_hosts.add("host.docker.internal")
        if url.scheme not in {"http", "https"} or url.host not in allowed_hosts or (
            url.userinfo or url.query or url.fragment
        ):
            raise ValueError("OLLAMA_URL must address a local Ollama service.")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))

    @classmethod
    def from_env(cls, model: str) -> Self:
        return cls(
            base_url=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"),
            model=model,
            timeout_seconds=float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180")),
        )

    def session(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.timeout, trust_env=False, headers={"Accept-Encoding": "identity"})

    async def request_json(
        self,
        client: httpx.AsyncClient,
        method: str,
        path: str,
        *,
        json: dict[str, object] | None = None,
    ) -> object:
        try:
            body = bytearray()
            async with timeout(self.timeout.read):
                async with client.stream(method, f"{self.base_url}{path}", json=json) as response:
                    response.raise_for_status()
                    if response.headers.get("content-encoding", "identity").casefold() != "identity":
                        raise OllamaResponseError
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > MAX_MODEL_RESPONSE_BYTES:
                            raise OllamaResponseError
                        body.extend(chunk)
        except httpx.ConnectTimeout as exc:
            raise OllamaUnavailable from exc
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise OllamaTimeout from exc
        except httpx.TransportError as exc:
            raise OllamaUnavailable from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 503:
                raise OllamaUnavailable from exc
            raise OllamaResponseError from exc
        except httpx.DecodingError as exc:
            raise OllamaResponseError from exc

        try:
            return json_codec.loads(body)
        except (ValueError, RecursionError) as exc:
            raise OllamaResponseError from exc


class OllamaService(OllamaClient):
    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        output_schema: dict[str, object] | None = None,
        options: dict[str, object] | None = None,
    ) -> str:
        request: dict[str, object] = {"model": self.model, "prompt": prompt, "stream": False}
        if system is not None:
            request["system"] = system
        if output_schema is not None:
            request["format"] = output_schema
        request["options"] = {"num_predict": 768} if options is None else options
        async with self.session() as client:
            payload = await self.request_json(
                client,
                "POST",
                "/api/generate",
                json=request,
            )

        answer = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(answer, str) or len(answer) > MAX_GENERATED_CHARS or not answer.strip():
            raise OllamaResponseError
        return answer


def get_ollama_service() -> OllamaService:
    return OllamaService.from_env(os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b"))

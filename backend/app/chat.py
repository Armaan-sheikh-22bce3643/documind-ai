from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, StringConstraints

from .ollama import (
    OllamaResponseError,
    OllamaService,
    OllamaTimeout,
    OllamaUnavailable,
    get_ollama_service,
)

router = APIRouter(prefix="/api", tags=["chat"])


class ChatRequest(BaseModel):
    question: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=2000)]


class ChatResponse(BaseModel):
    answer: str
    model: str


@router.post(
    "/chat",
    response_model=ChatResponse,
    responses={
        status.HTTP_502_BAD_GATEWAY: {"description": "Ollama generation failed"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Ollama is unavailable"},
        status.HTTP_504_GATEWAY_TIMEOUT: {"description": "Ollama generation timed out"},
    },
)
async def chat(
    request: ChatRequest, ollama: Annotated[OllamaService, Depends(get_ollama_service)]
) -> ChatResponse:
    try:
        answer = await ollama.generate(request.question)
    except OllamaUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Ollama is unavailable."
        ) from None
    except OllamaTimeout:
        raise HTTPException(
            status.HTTP_504_GATEWAY_TIMEOUT, "Ollama generation timed out."
        ) from None
    except OllamaResponseError:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Ollama could not generate an answer."
        ) from None

    return ChatResponse(answer=answer, model=ollama.model)

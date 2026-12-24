import re
from collections.abc import Sequence
from contextlib import nullcontext
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy.engine import RowMapping

from .embeddings import OllamaEmbeddingService
from .evidence import MODEL_INSTRUCTION, is_exact_excerpt
from .ollama import OllamaResponseError, OllamaService, OllamaTimeout
from .rag_prompt import (
    EVIDENCE_PROMPT,
    PASSAGE_EVIDENCE_PROMPT,
    PASSAGE_PROMPT,
    QUOTE_EVIDENCE_PROMPT,
    QUOTE_PROMPT,
    SYSTEM_PROMPT,
    Citation,
    build_evidence_prompt,
    build_passage_prompt,
    build_prompt,
    serialize_sources,
)
from .rag_trace import RAGTrace
from .repository import DocumentRepository
from .retrieval import retrieve_chunks

INSUFFICIENT_INFORMATION = (
    "I couldn't find enough information in the uploaded documents to answer that question."
)


class RAGGenerationError(Exception):
    pass


class RAGGenerationTimeout(Exception):
    pass


class RAGAnswer(BaseModel):
    answer: str = INSUFFICIENT_INFORMATION
    status: Literal["answered", "insufficient_context"] = "insufficient_context"
    citations: list[Citation] = Field(
        default_factory=list,
        description="Referenced source chunks. A valid citation does not verify the answer's claims.",
    )


class ModelExcerpt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    quote: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4800)]
    source_id: Annotated[str, StringConstraints(max_length=16)]


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    missing_detail: Annotated[str, StringConstraints(strip_whitespace=True)]
    excerpts: Annotated[list[ModelExcerpt], Field(max_length=16)]


class EvidenceVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    missing_detail: Annotated[str, StringConstraints(strip_whitespace=True)]
    verdict: Literal["answers", "insufficient"]


class PassageSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ids: Annotated[list[int], Field(max_length=16)]


class PassageVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    supported: bool


class QuoteSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    excerpts: Annotated[list[ModelExcerpt], Field(max_length=16)]


class QuoteVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    verdict: Literal["insufficient", "answers"]


def passage_catalog(sources: Sequence[Citation]) -> list[dict]:
    passages = []
    for source in sources:
        # Keep original text, including qualifications within each sentence.
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", source.content):
            if part.strip():
                passages.append({
                    "id": len(passages) + 1, "source_id": f"[{source.citation_id}]",
                    "filename": source.filename, "page_number": source.page_number, "quote": part.strip(),
                })
    return passages


def _substantially_overlaps(first: str, second: str) -> bool:
    if first in second or second in first:
        return True
    minimum = (85 * min(len(first), len(second)) + 99) // 100
    first_start = first.rfind(second[:minimum])
    second_start = second.rfind(first[:minimum])
    return (first_start >= 0 and second.startswith(first[first_start:])) or (
        second_start >= 0 and first.startswith(second[second_start:])
    )


def _select_sources(
    rows: Sequence[RowMapping], min_similarity: float, max_context_chars: int,
    trace: RAGTrace | None = None,
    *, use_passages: bool = False,
) -> list[Citation]:
    sources: list[Citation] = []
    kept = []
    overlap = []
    budget = []
    for rank, row in enumerate(rows, start=1):
        if row["similarity_score"] < min_similarity:
            continue
        kept.append(rank)
        candidate = Citation(
            citation_id=f"S{len(sources) + 1}",
            document_id=row["document_id"],
            filename=row["filename"],
            page_number=row["page_number"],
            content=row["content"],
        )
        if any(
            source.document_id == candidate.document_id
            and source.page_number == candidate.page_number
            and _substantially_overlaps(source.content, candidate.content)
            for source in sources
        ):
            overlap.append(rank)
            continue
        next_sources = [*sources, candidate]
        serialized = (
            build_passage_prompt("", passage_catalog(next_sources))
            if use_passages else serialize_sources(next_sources)
        )
        if len(serialized) <= max_context_chars:
            sources.append(candidate)
        else:
            budget.append(rank)
    if trace:
        trace.record("context_preparation", after_similarity=kept, overlap_removed=overlap, budget_excluded=budget)
    return sources


def _invalid(trace: RAGTrace | None, reason: str) -> RAGAnswer:
    if trace:
        trace.record("validation", accepted=False, reason=reason)
    return RAGAnswer()


def _validate_answer(
    answer: ModelAnswer, sources: Sequence[Citation], trace: RAGTrace | None = None,
) -> RAGAnswer:
    if answer.missing_detail or not answer.excerpts:
        return _invalid(trace, "model_abstained")
    by_marker = {f"[{source.citation_id}]": source for source in sources}
    used_sources: dict[str, Citation] = {}
    passages: dict[tuple[str, str], None] = {}
    for excerpt in answer.excerpts:
        source = by_marker.get(excerpt.source_id)
        quote = excerpt.quote
        if source is None:
            return _invalid(trace, "unknown_source_id")
        if "[" in quote or "]" in quote:
            return _invalid(trace, "citation_marker_in_quote")
        if MODEL_INSTRUCTION.search(quote):
            return _invalid(trace, "instruction_like_evidence")
        if not is_exact_excerpt(quote, source.content):
            return _invalid(trace, "quote_does_not_match_source")
        if not any(character.isalnum() for character in quote):
            return _invalid(trace, "empty_evidence")
        used_sources[excerpt.source_id] = source
        passages[(quote, excerpt.source_id)] = None
    if trace:
        trace.record("validation", accepted=True, source_ids=list(used_sources))
    return RAGAnswer(
        answer=" ".join(f"{quote} {marker}" for quote, marker in passages),
        status="answered",
        citations=list(used_sources.values()),
    )


class RAGService:
    def __init__(
        self,
        repository: DocumentRepository,
        embeddings: OllamaEmbeddingService,
        generator: OllamaService,
        *,
        min_similarity: float,
        max_context_chars: int,
        profile: str = "baseline",
        trace: RAGTrace | None = None,
    ) -> None:
        if not -1 <= min_similarity <= 1 or max_context_chars < 1:
            raise ValueError("Invalid RAG relevance threshold or context budget.")
        self.repository = repository
        self.embeddings = embeddings
        self.generator = generator
        self.min_similarity = min_similarity
        self.max_context_chars = max_context_chars
        if profile not in {"baseline", "passages", "passages_verified", "quotes_verified"}:
            raise ValueError("Invalid RAG profile.")
        self.profile = profile
        self.trace = trace

    def _time(self, stage: str):
        return self.trace.time(stage) if self.trace else nullcontext()

    async def ask(self, question: str, *, document_id: UUID | None, top_k: int) -> RAGAnswer:
        status = "error"
        try:
            with self._time("total"):
                result = await self._ask(question, document_id=document_id, top_k=top_k)
            status = result.status
            return result
        finally:
            if self.trace:
                self.trace.record("final", status=status)

    async def _ask(self, question: str, *, document_id: UUID | None, top_k: int) -> RAGAnswer:
        with self._time("retrieval"):
            rows = await retrieve_chunks(
                question, top_k=top_k, document_id=document_id, embeddings=self.embeddings,
                repository=self.repository,
            )
        if self.trace:
            metadata = [
                {"document_id": str(row["document_id"]), "page_number": row["page_number"],
                 "similarity_score": row["similarity_score"]}
                for row in rows
            ]
            content = None
            if self.trace.include_content:
                content = [{"filename": row["filename"], "text": row["content"]} for row in rows]
            self.trace.record("retrieved", chunks=metadata, content=content)
        with self._time("prepare_context"):
            sources = _select_sources(
                rows, self.min_similarity, self.max_context_chars, self.trace,
                use_passages=self.profile in {"passages", "passages_verified"},
            )
        try:
            for attempt in (1, 2):
                if not sources:
                    break
                if self.trace:
                    self.trace.record("attempt", number=attempt)
                with self._time("select_evidence"):
                    answer, selected = await self._select(question, sources)
                with self._time("validate_citations"):
                    result = RAGAnswer() if answer is None else _validate_answer(answer, sources, self.trace)
                if result.status == "insufficient_context":
                    return result
                if self.profile == "passages":
                    if self.trace:
                        self.trace.record("verification_skipped")
                    return result
                with self._time("verify_evidence"):
                    accepted = await self._verify(question, answer, selected)
                if accepted:
                    return result
                rejected = {citation.citation_id for citation in result.citations}
                sources = [source for source in sources if source.citation_id not in rejected]
                if self.trace:
                    self.trace.record("retry", available=attempt == 1 and bool(sources), rejected=sorted(rejected))
        except OllamaTimeout as exc:
            if self.trace:
                self.trace.record("generation_error", reason="timeout")
            raise RAGGenerationTimeout from exc
        except ValidationError as exc:
            if self.trace:
                self.trace.record("generation_error", reason="invalid_structured_output")
            raise RAGGenerationError from exc
        except OllamaResponseError as exc:
            if self.trace:
                self.trace.record("generation_error", reason="invalid_model_response")
            raise RAGGenerationError from exc
        return RAGAnswer()

    async def _select(self, question: str, sources: Sequence[Citation]):
        baseline = self.profile == "baseline"
        quote_profile = self.profile == "quotes_verified"
        catalog = [] if baseline or quote_profile else passage_catalog(sources)
        prompt = build_prompt(question, sources) if baseline or quote_profile else build_passage_prompt(question, catalog)
        if self.trace:
            self.trace.record(
                "model_context", characters=len(prompt),
                sources=[{"source_id": source.citation_id, "document_id": str(source.document_id),
                          "page_number": source.page_number} for source in sources], content=prompt,
            )
        if baseline:
            schema, system, tokens = ModelAnswer, SYSTEM_PROMPT, 400
        elif quote_profile:
            schema, system, tokens = QuoteSelection, QUOTE_PROMPT, 400
        else:
            schema, system, tokens = PassageSelection, PASSAGE_PROMPT, 120
        raw = await self.generator.generate(
            prompt, system=system, output_schema=schema.model_json_schema(),
            options={"temperature": 0, "num_predict": tokens},
        )
        if self.trace:
            self.trace.record("selection_output", characters=len(raw), content=raw)
        if baseline:
            answer = ModelAnswer.model_validate_json(raw)
            selected = []
        elif quote_profile:
            excerpts = QuoteSelection.model_validate_json(raw).excerpts
            answer = ModelAnswer(missing_detail="", excerpts=excerpts)
            by_id = {f"[{source.citation_id}]": source for source in sources}
            selected = [
                {"quote": excerpt.quote, "filename": source.filename, "page_number": source.page_number}
                for excerpt in excerpts if (source := by_id.get(excerpt.source_id))
            ]
        else:
            selection = PassageSelection.model_validate_json(raw)
            if any(not 1 <= passage_id <= len(catalog) for passage_id in selection.ids):
                if self.trace:
                    self.trace.record("validation", accepted=False, reason="unknown_passage_id")
                return None, []
            selected = [catalog[passage_id - 1] for passage_id in dict.fromkeys(selection.ids)]
            answer = ModelAnswer(missing_detail="", excerpts=[
                ModelExcerpt(quote=passage["quote"], source_id=passage["source_id"]) for passage in selected
            ])
        if self.trace:
            self.trace.record(
                "selection", count=len(answer.excerpts), explicitly_missing=bool(answer.missing_detail),
                content=[excerpt.model_dump() for excerpt in answer.excerpts],
            )
        return answer, selected

    async def _verify(self, question: str, answer: ModelAnswer, selected: list[dict]) -> bool:
        baseline = self.profile == "baseline"
        quote_profile = self.profile == "quotes_verified"
        if baseline:
            quotes = list(dict.fromkeys(excerpt.quote for excerpt in answer.excerpts))
            prompt = build_evidence_prompt(question, quotes)
            schema, system, tokens = EvidenceVerdict, EVIDENCE_PROMPT, 120
        elif quote_profile:
            prompt = build_passage_prompt(question, selected)
            schema, system, tokens = QuoteVerdict, QUOTE_EVIDENCE_PROMPT, 45
        else:
            prompt = build_passage_prompt(question, selected)
            schema, system, tokens = PassageVerdict, PASSAGE_EVIDENCE_PROMPT, 45
        raw = await self.generator.generate(
            prompt, system=system, output_schema=schema.model_json_schema(),
            options={"temperature": 0, "num_predict": tokens},
        )
        if self.trace:
            self.trace.record("verification_output", characters=len(raw), content=raw)
        if baseline:
            verdict = EvidenceVerdict.model_validate_json(raw)
            accepted = verdict.verdict == "answers" and verdict.missing_detail.casefold() in {"", "none"}
        elif quote_profile:
            accepted = QuoteVerdict.model_validate_json(raw).verdict == "answers"
        else:
            accepted = PassageVerdict.model_validate_json(raw).supported
        if self.trace:
            self.trace.record("verification", accepted=accepted)
        return accepted

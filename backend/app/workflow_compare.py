import re
from collections import defaultdict
from decimal import Decimal

from .evidence import is_exact_excerpt
from .workflow_models import (
    CompareInputs, ComparisonResult, Evidence, ExtractionResult, Fact, Finding, ReadResult, VerificationInput,
)
from .workflow_tools import NUMBER, ToolRequestError, quote_matches

MAX_FINDINGS = 32
MODAL = re.compile(r"\b(?:not allowed|not permitted|must not|shall not|may not|prohibited|forbidden|allowed|permitted|must|shall|may)\b")
PROHIBITION = {"not allowed", "not permitted", "must not", "shall not", "may not", "prohibited", "forbidden"}
NUMBER_NOTATION = re.compile(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")


def normalized(value: str) -> str:
    return " ".join(value.casefold().split()).rstrip(".")


def _facts_by_topic(extracted: ExtractionResult) -> dict[tuple[str, str], list[Fact]]:
    groups = defaultdict(list)
    seen = set()
    for fact in extracted.facts:
        passage = normalized(fact.passage)
        key = ("numeric_clause", NUMBER.sub("#", passage)) if fact.literal_numeric_clause else ("topic", normalized(fact.topic))
        if (key, passage) not in seen:
            groups[key].append(fact)
            seen.add((key, passage))
    return groups


def _finding(
    kind: str, a: Fact | None, b: Fact | None, explanation: str, *, verified: bool = False,
) -> Finding:
    return Finding(
        finding_type=kind, topic=(a or b).topic,
        document_a_passage=a.passage if a else None, document_b_passage=b.passage if b else None,
        document_a_citations=(a.evidence,) if a else (), document_b_citations=(b.evidence,) if b else (),
        explanation=explanation, verification_status="verified" if verified else "uncertain",
    )


def _compare_pair(a: Fact, b: Fact) -> Finding | None:
    left, right = normalized(a.passage), normalized(b.passage)
    left_modal, right_modal = MODAL.findall(left), MODAL.findall(right)
    if (
        len(left_modal) == len(right_modal) == 1
        and (left_modal[0] in PROHIBITION) != (right_modal[0] in PROHIBITION)
        and MODAL.sub("#", left) == MODAL.sub("#", right)
    ):
        return _finding(
            "possible_contradiction", a, b,
            "The passages use opposing permission or requirement wording under the same stated condition.",
        )
    if (
        ((a.explicit_heading and b.explicit_heading) or (a.literal_numeric_clause and b.literal_numeric_clause))
        and NUMBER.sub("#", left) == NUMBER.sub("#", right)
    ):
        left_values, right_values = NUMBER.findall(left), NUMBER.findall(right)
        if left_values and all(NUMBER_NOTATION.fullmatch(item) for item in [*left_values, *right_values]):
            if [Decimal(item.replace(",", "")) for item in left_values] == [
                Decimal(item.replace(",", "")) for item in right_values
            ]:
                return None
            return _finding(
                "changed", a, b,
                "The cited clauses state different numerical values with otherwise matching wording.",
                verified=True,
            )
    return _finding(
        "changed", a, b,
        "The cited passages under the matching topic use different wording. Review the scope and meaning.",
    )


def _unmatched(
    a: Fact | None, b: Fact | None, other: ExtractionResult, *, multiple: bool, complete_inventories: bool,
) -> Finding:
    fact = a or b
    # Only claim a labeled-section change where both inventories can be checked mechanically.
    if (
        not multiple and fact.explicit_heading and complete_inventories
        and not any(normalized(fact.topic) in normalized(item.evidence.quote) for item in other.facts)
    ):
        side, opposite = ("A", "B") if a else ("B", "A")
        return _finding(
            "removed" if a else "added", a, b,
            f"The labeled section appears in document {side}. Its heading is absent from the fully inspected "
            f"labeled sections of document {opposite}.",
            verified=True,
        )
    return _finding(
        "unmatched", a, b,
        "The workflow could not establish a unique counterpart in the inspected passages.",
    )


def compare_facts(request: CompareInputs) -> ComparisonResult:
    a, b = request.document_a, request.document_b
    if a.coverage.document.document_id == b.coverage.document.document_id:
        raise ToolRequestError("Comparison requires two document scopes.")
    left, right = _facts_by_topic(a), _facts_by_topic(b)
    complete_inventories = a.coverage.structured_sections_complete and b.coverage.structured_sections_complete
    findings = []
    for key in dict.fromkeys([*left, *right]):
        a_items, b_items = left.get(key, []), right.get(key, [])
        a_texts = {normalized(fact.passage) for fact in a_items}
        b_texts = {normalized(fact.passage) for fact in b_items}
        a_diff = [fact for fact in a_items if normalized(fact.passage) not in b_texts]
        b_diff = [fact for fact in b_items if normalized(fact.passage) not in a_texts]
        if len(a_diff) == len(b_diff) == 1:
            if finding := _compare_pair(a_diff[0], b_diff[0]):
                findings.append(finding)
            continue
        findings.extend(
            _unmatched(fact, None, b, multiple=bool(b_items) or len(a_items) > 1,
                       complete_inventories=complete_inventories)
            for fact in a_diff
        )
        findings.extend(
            _unmatched(None, fact, a, multiple=bool(a_items) or len(b_items) > 1,
                       complete_inventories=complete_inventories)
            for fact in b_diff
        )
    limits = []
    for side, extraction in (("A", a), ("B", b)):
        if not extraction.coverage.complete:
            limits.append(f"Document {side} was partially inspected. Unmatched passages may have counterparts elsewhere.")
        if not extraction.coverage.structured_sections_complete:
            limits.append(f"Document {side} lacks a complete labeled-section inventory. Prose extraction may miss facts.")
        if extraction.rejected_candidates:
            limits.append(f"Document {side} had {extraction.rejected_candidates} invalid model fact candidates.")
        if extraction.skipped_model_batches:
            limits.append(f"Document {side} had {extraction.skipped_model_batches} prose batches or passages outside model limits.")
    if len(findings) > MAX_FINDINGS:
        limits.append(f"The findings list was capped at {MAX_FINDINGS} items.")
    return ComparisonResult(
        document_a=a.coverage, document_b=b.coverage, findings=tuple(findings[:MAX_FINDINGS]),
        limitations=tuple(limits), model_requests=a.model_requests + b.model_requests,
    )


def _side_verified(text: str | None, citations: tuple[Evidence, ...], original: ReadResult) -> bool:
    if text is None:
        return not citations
    if not citations:
        return False
    chunks = {passage.chunk_id: passage for passage in original.passages}
    return all(
        (chunk := chunks.get(citation.chunk_id)) is not None
        and citation.document_id == chunk.document_id == original.coverage.document.document_id
        and citation.page_number == chunk.page_number
        and citation.filename == original.coverage.document.filename
        and quote_matches(citation.quote, chunk)
        and is_exact_excerpt(text, citation.quote)
        for citation in citations
    )


def verify_citations(request: VerificationInput) -> ComparisonResult:
    comparison = request.comparison
    if (
        comparison.document_a.document != request.document_a.coverage.document
        or comparison.document_b.document != request.document_b.coverage.document
    ):
        raise ToolRequestError("Comparison and evidence scopes do not match.")
    accepted = tuple(
        finding for finding in comparison.findings
        if _side_verified(finding.document_a_passage, finding.document_a_citations, request.document_a)
        and _side_verified(finding.document_b_passage, finding.document_b_citations, request.document_b)
    )
    rejected = len(comparison.findings) - len(accepted)
    if not rejected:
        return comparison
    return comparison.model_copy(update={
        "findings": accepted,
        "limitations": (*comparison.limitations, f"Withheld {rejected} findings that failed stored quotation verification."),
    })

import io
import re
from html import escape

import pymupdf

from .pdf import pdf_lock
from .workflow_reports import ReportRenderError


PAGE = pymupdf.paper_rect("a4")
LEFT = 46
RIGHT = PAGE.width - LEFT
TOP = 69
BOTTOM = PAGE.height - 55
CSS = """
body { margin: 0; color: #17263a; font-family: sans-serif; font-size: 10pt; line-height: 1.45; }
h1 { color: #12263b; font-size: 30pt; line-height: 1.08; margin: 0 0 12pt; }
h2 { color: #0c655c; font-size: 16pt; margin: 0 0 7pt; }
h3 { color: #17263a; font-size: 12pt; margin: 0 0 4pt; }
p { margin: 0 0 5pt; overflow-wrap: break-word; }
.small { color: #44586c; font-size: 9pt; }
.flag { color: #7a3f12; font-weight: bold; }
.metric { color: #0c655c; font-size: 13pt; font-weight: bold; }
.source { color: #304559; background: #eef4f5; padding: 6pt; }
"""
ANALYSIS_SECTIONS = {
    "obligations": "Obligations", "deadlines": "Deadlines", "financial_requirements": "Financial requirements",
    "risk_indicators": "Risk indicators", "responsibilities": "Responsibilities",
}
COMPARISON_SECTIONS = {
    "added": "Added sections", "removed": "Removed sections", "changed": "Modified values and wording",
    "possible_contradiction": "Potential contradictions", "unmatched": "Unmatched clauses",
}
EVIDENCE_ROLES = {"a": "Document A", "b": "Document B", "document": "Document"}


def _text(value, *, wrap_tokens: bool = True) -> str:
    # Break only long uninterrupted runs so the renderer cannot clip filenames or quoted tokens.
    parts = re.split(r"(\s+)", str(value))
    escaped = []
    for index, part in enumerate(parts):
        if not wrap_tokens or index % 2 or pymupdf.get_text_length(part, fontsize=10) <= 190:
            escaped.append(escape(part))
        else:
            # Prefer punctuation boundaries and keep the final filename suffix together.
            runs = re.split(r"(?<=[/_-])", part)
            escaped.append("&#8203;".join(
                escape(run[i:i + 18]) for run in runs for i in range(0, len(run), 18)
            ))
    return "".join(escaped).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")


def _p(value, style="", *, wrap_tokens: bool = True) -> str:
    return f'<p class="{style}">{_text(value, wrap_tokens=wrap_tokens)}</p>'


def _label(label, value, *, wrap_tokens: bool = True) -> str:
    return f"<p><b>{_text(label)}</b> &nbsp; {_text(value, wrap_tokens=wrap_tokens)}</p>"


class _Layout:
    def __init__(self, writer):
        self.writer = writer
        self.device = writer.begin_page(PAGE)
        self.y = TOP

    def _next_page(self):
        self.writer.end_page()
        self.device = self.writer.begin_page(PAGE)
        self.y = TOP

    def _place(self, story, left, right):
        more, filled = story.place((left, self.y, right, BOTTOM))
        if filled[2] > right + 1 or (more and filled[3] <= self.y and self.y <= TOP + 22):
            raise ReportRenderError("Report content could not be laid out.")
        story.draw(self.device)
        return more, filled[3]

    def block(self, html: str, *, reserve: int = 38):
        if self.y + reserve > BOTTOM:
            self._next_page()
        story = pymupdf.Story(html, user_css=CSS)
        while True:
            more, end = self._place(story, LEFT, RIGHT)
            if not more:
                self.y = end + 8
                return
            self._next_page()

    def evidence_columns(self, left_html: str, right_html: str):
        if self.y + 80 > BOTTOM:
            self._next_page()
        middle = PAGE.width / 2
        columns = [
            (pymupdf.Story(left_html, user_css=CSS), LEFT, middle - 10, "Document A"),
            (pymupdf.Story(right_html, user_css=CSS), middle + 10, RIGHT, "Document B"),
        ]
        while columns:
            remaining = []
            bottom = self.y
            for story, left, right, label in columns:
                more, end = self._place(story, left, right)
                bottom = max(bottom, end)
                if more:
                    remaining.append((story, left, right, label))
            columns = remaining
            if columns:
                self._next_page()
                for _, left, right, label in columns:
                    self._place(pymupdf.Story(_p(f"{label} · source evidence continued", "small"), user_css=CSS), left, right)
                self.y += 22
            else:
                self.y = bottom + 12


def _source(citation: dict) -> str:
    label = f"{citation['filename']} · source page {citation['page_number']}"
    return _p(label, "small") + _p(citation["quote"], "source")


def _comparison_column(finding, side):
    html = f"<h3>{EVIDENCE_ROLES[side]}</h3>"
    citations = [citation for citation in finding["citations"] if citation["side"] == side]
    passage = finding[f"document_{side}_passage"]
    if passage and all(passage != citation["quote"] for citation in citations):
        html += _p(passage)
    return html + ("".join(map(_source, citations)) if citations else _p("No source quotation recorded for this side.", "small"))


def _verification(finding):
    if finding["verification_status"] == "verified":
        return _p("Verified source evidence", "small")
    return _p("Human review required", "flag")


def _comparison(layout, data):
    layout.block("<h2>Comparison findings</h2>" + _p("Direction · Document A to Document B"))
    for key, title in COMPARISON_SECTIONS.items():
        selected = [finding for finding in data["findings"] if finding["finding_type"] == key]
        if not selected:
            continue
        verified = sum(finding["verification_status"] == "verified" for finding in selected)
        layout.block(f"<h2>{title}</h2>" + _p(f"{verified} verified · {len(selected) - verified} for review", "small"))
        for finding in selected:
            layout.block(f"<h3>{_text(finding['finding_id'])} · {_text(finding['topic'])}</h3>"
                         + _verification(finding) + _p(finding["explanation"]), reserve=110)
            layout.evidence_columns(_comparison_column(finding, "a"), _comparison_column(finding, "b"))


def _analysis(layout, data):
    details = {
        "responsible_party": "Responsible party", "required_action": "Required action",
        "deliverable": "Deliverable", "conditions": "Conditions", "dependency": "Dependency",
        "completion_requirement": "Completion requirement", "deadline_text": "Deadline wording",
        "reference_text": "Reference wording", "calendar_date": "Calendar date", "amount_text": "Financial value",
        "category": "Risk category", "kind": "Type",
    }
    for operation in data["selected_operations"]:
        layout.block(f"<h2>{ANALYSIS_SECTIONS[operation]}</h2>", reserve=78)
        selected = [finding for finding in data["findings"] if finding["operation"] == operation]
        if not selected:
            layout.block(_p("No findings were recorded for this operation.", "small"))
        for finding in selected:
            html = f"<h3>{_text(finding['finding_id'])} · {_text(finding['title'])}</h3>" + _verification(finding)
            if finding.get("basis"):
                html += _label("Risk basis", "Directly stated term" if finding["basis"] == "stated_term" else "Interpretation")
            if all(finding["description"] != item["quote"] for item in finding["citations"]):
                html += _p(finding["description"])
            for key, label in details.items():
                if finding.get(key):
                    value = finding[key].replace("_", " ") if key in {"kind", "category"} else finding[key]
                    html += _label(label, value)
            layout.block(html + "".join(map(_source, finding["citations"])), reserve=85)


def _front_matter(layout, data, title):
    workflow = data["workflow"]
    status = "Partial · scope or processing limits apply" if data["partial"] else "Completed"
    layout.block(f"<h1>{title}</h1>" + _p(status, "flag" if data["partial"] else "metric")
                 + _label("Workflow ID", workflow["workflow_id"], wrap_tokens=False)
                 + _label("Executed", workflow["created_at"])
                 + _label("Processing duration", f"{workflow['duration_ms']:,} ms" if workflow["duration_ms"] is not None else "Unavailable"))
    summary = data["summary"]
    overview = []
    if data["comparison_direction"]:
        for key, label in COMPARISON_SECTIONS.items():
            entries = [item for item in data["findings"] if item["finding_type"] == key]
            verified = sum(item["verification_status"] == "verified" for item in entries)
            if entries:
                overview.append(_label(label, f"{verified} verified, {len(entries) - verified} for review"))
    else:
        for operation in data["selected_operations"]:
            count = sum(item["operation"] == operation for item in data["findings"])
            overview.append(_label(ANALYSIS_SECTIONS[operation], count))
    layout.block("<h2>Executive summary</h2>" + _p(
        f"{summary['total']} findings   /   {summary['verified']} verified   /   {summary['requires_review']} for review",
        "metric",
    ) + "".join(overview) + (_p(data["human_review_notice"], "small")
                             if summary["total"] else _p("The workflow recorded no findings.")))
    layout.block("<h2>Documents and coverage</h2>", reserve=80)
    for document in data["documents"]:
        coverage = document["coverage"]
        pages = ", ".join(map(str, coverage["inspected_pages"])) or "None"
        scope = "Complete indexed coverage" if coverage["complete"] else "Partial indexed coverage"
        layout.block(f"<h3>{EVIDENCE_ROLES[document['role']]}</h3>" + _p(document["filename"])
                     + _p(f"Document ID · {document['document_id']}", "small", wrap_tokens=False)
                     + _p(f"{document['page_count']} pages · {coverage['inspected_chunks']} of {document['chunk_count']} indexed chunks inspected", "small")
                     + _p(f"{scope} · Inspected pages: {pages}", "small"))
    coverage_note = "Coverage describes the stored text inspected by the workflow. Uninspected or unindexed material can affect interpretation."
    limitations = "".join(_p(item) for item in data["limitations"])
    layout.block("<h2>Limitations and review</h2>" + limitations + _p(coverage_note, "small")
                 + _p(data["human_review_notice"], "small"))


def render_pdf(data: dict) -> bytes:
    comparison = data["workflow"]["workflow_type"] == "compare"
    title = "Document comparison report" if comparison else "Document analysis report"
    buffer = io.BytesIO()
    with pdf_lock:
        with pymupdf.DocumentWriter(buffer) as writer:
            layout = _Layout(writer)
            _front_matter(layout, data, title)
            if comparison:
                _comparison(layout, data)
            else:
                _analysis(layout, data)
            writer.end_page()
        with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as document:
            document.set_metadata({"title": title, "author": "DocuMind AI", "creator": "DocuMind AI"})
            ink, teal = (0.10, 0.17, 0.24), (0.05, 0.39, 0.35)
            for page in document:
                page.draw_rect((LEFT, 30, LEFT + 5, 47), color=None, fill=teal)
                page.insert_text((LEFT + 14, 43), "DocuMind AI", fontname="hebo", fontsize=13, color=ink)
                page.draw_line((LEFT, 55), (RIGHT, 55), color=teal, width=0.7)
                page.draw_line((LEFT, PAGE.height - 43), (RIGHT, PAGE.height - 43), color=teal, width=0.7)
                footer = "PARTIAL WORKFLOW REPORT" if data["partial"] else "WORKFLOW REPORT"
                page.insert_text((LEFT, PAGE.height - 28), footer, fontsize=8, color=ink)
                number = f"Page {page.number + 1} of {len(document)}"
                width = pymupdf.get_text_length(number, fontsize=8)
                page.insert_text((RIGHT - width, PAGE.height - 28), number, fontsize=8, color=ink)
            return document.tobytes(deflate=True, no_new_id=True)

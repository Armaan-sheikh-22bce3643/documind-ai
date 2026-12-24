import re
from datetime import date, datetime
from decimal import Decimal

from .analysis_models import AnalysisOperation, Deadline, FinancialRequirement, Obligation, Responsibility, RiskIndicator
from .workflow_models import Evidence
from .evidence import MODEL_INSTRUCTION
from .workflow_tools import HEADING

MODAL = re.compile(r"\b(?:shall(?: not)?|must(?: not)?|is required to|are required to|is responsible for|are responsible for)\b", re.I)
CONDITION = re.compile(r"\b(?:provided that|subject to|conditional on|contingent on|only after|only if|if|unless|upon|after|once|when)\s+[^.;]+", re.I)
DELIVERABLE = re.compile(r"\b(?:submit|deliver|file|provide|send)\s+(.+?)(?=\s+(?:by|within|before|after|on|to|if|when|upon)\b|[.;]|$)", re.I)
MONTHS = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
EXPLICIT_DATE = re.compile(
    rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/\d{{1,2}}/\d{{4}}|"
    rf"{MONTHS}\s+\d{{1,2}},?\s+\d{{4}}|\d{{1,2}}\s+{MONTHS}\s+\d{{4}})\b", re.I,
)
RELATIVE = re.compile(
    r"\b(?:(?:within|in|for|at least|no later than|up to)\s+)?"
    r"\d+(?:\.\d+)?\s+(?:(?:business|calendar|working)\s+)?(?:days?|weeks?|months?|years?|hours?)"
    r"(?:\s+(?:of|after|from|before|following)\s+[^,.;]+)?\b", re.I,
)
REFERENCE = re.compile(r"\b(?:of|after|from|before|following)\s+[^,.;]+", re.I)
RECURRING = re.compile(
    r"\bon the (?:first|last|\d{1,2}(?:st|nd|rd|th))(?: day)? of (?:each|every) (?:month|quarter|year)\b|"
    r"\b(?:every|each)\s+(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|month|week|year|quarter|day)\b"
    r"|(?:\d{1,2}(?:st|nd|rd|th))\s+of\s+the\s+month\b)|\b(?:weekly|monthly|quarterly|annually)\b", re.I,
)
UNRESOLVED = re.compile(
    r"\b(?:promptly|as soon as practicable|as soon as possible|within a reasonable (?:time|period)|"
    r"at a time to be agreed|date to be determined|deadline TBD|by mutual agreement)\b", re.I,
)
TIMING = re.compile(
    r"\b(?:due|deadline|submit\w*|submission|deliver\w*|pay|payment|warranty|renew\w*|expir\w*|inspect|"
    r"backups?|report\w*|review\w*|notice|within|no later than|retain|respond|complet\w*|return)\b", re.I,
)
CURRENCY = r"(?:SAR|USD|EUR|GBP|AED|INR|CAD|AUD|JPY|QAR|KWD|dollars?|riyals?|euros?|pounds?|credits?)"
DIGITS = r"\d+(?:,\d{3})*(?:\.\d+)?"
MONEY = re.compile(rf"(?:[$€£₹]\s*{DIGITS}|\b{CURRENCY}\s+{DIGITS}\b|\b{DIGITS}\s+{CURRENCY}\b)", re.I)
PERCENT = re.compile(rf"(?<!\w){DIGITS}\s*(?:%|percent\b)", re.I)
PENALTY = re.compile(r"\b(?:penalt(?:y|ies)|late fee|liquidated damages|fine of)\b", re.I)
PAYMENT = re.compile(
    r"\b(?:pay(?:s|ing)?|paid|payments?|payable|invoice\w*|deposits?|instal[l]?ments?|salar(?:y|ies)|wages?|payroll)\b", re.I,
)
LEAVE = re.compile(r"\b(?:leave|vacation|time off|holidays?)\b", re.I)
LEAVE_PAYMENT = re.compile(
    r"\b(?:pay(?:s|ing)?\s+(?:out\b|\w+\s+(?:for|during)\b)|paid\s+out|payouts?|payments?|"
    r"payable|reimburse\w*|cash(?:ed)?\s+out|salar(?:y|ies)|wages?|payroll)\b", re.I,
)
LIABILITY = re.compile(r"\b(?:liabilit(?:y|ies)|liable|indemnif\w*|hold harmless)\b", re.I)
NON_PARTY = re.compile(r"\b(?:reports?|forms?|claims?|requests?|work|payments?|deliverables?|documentation|"
                       r"packages?|equipment|systems?|parts?|records?|tests?|specifications?)$", re.I)
NUMERICAL = re.compile(r"(?<!\w)\d+(?:[.,]\d+)*(?!\w)")
DECIMAL_NOTATION = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")
PASSIVE_AGENT = re.compile(
    r"\b(?:be|been)\s+\w+(?:ed|en)\s+by\s+(.+?)(?=\s+(?:by|within|before|after|if|unless|upon|once)\b|[.;,]|$)", re.I,
)
PARTY_ROLE = re.compile(
    r"\b(?:team|manager|officer|vendor|supplier|contractor|customer|employee|director|operator|integrator|lead|"
    r"supervisor|technician|staff|worker|personnel)s?$", re.I,
)


def fields(quote: str):
    heading = HEADING.fullmatch(quote)
    clause = heading[2] if heading else quote
    modal = MODAL.search(clause)
    if not modal:
        return None
    subject = clause[:modal.start()].strip(" ,:")
    if not subject:
        return None
    action = clause[modal.start():].rstrip(" .")
    if not clause[modal.end():].strip(" ."):
        return None
    party = subject if (
        len(subject.split()) <= 8 and not NON_PARTY.search(subject)
        and not CONDITION.match(subject) and not re.search(r"[,;:.]", subject)
        and not re.match(r"(?:it|they|this|that|there|someone|anyone|everyone)\b", subject, re.I)
        and (not re.match(r"all\b", subject, re.I) or PARTY_ROLE.search(subject))
        and not re.match(r"\s*(?:be|been)\s+\w+(?:ed|en)\b", clause[modal.end():], re.I)
    ) else None
    if party is None and (agent := PASSIVE_AGENT.search(action)) and PARTY_ROLE.search(agent[1]):
        party = agent[1]
    condition = CONDITION.search(clause)
    deliverable = DELIVERABLE.search(action)
    condition_text = condition[0] if condition else None
    return {
        "responsible_party": party, "required_action": action,
        "conditions": condition_text,
        "deliverable": deliverable[1].rstrip(" .") if deliverable else None,
        "dependency": condition_text if condition and re.match(r"(?:only after|after|upon|once)\b", condition[0], re.I) else None,
        "completion_requirement": (
            action if re.search(r"\b(?:acceptance criteria|complete|completion|final approval)\b", action, re.I) else None
        ),
    }


def _date(value: str) -> date | None:
    formats = ["%Y-%m-%d", "%B %d %Y", "%d %B %Y"]
    if "/" in value:
        first, second, _ = map(int, value.split("/"))
        if (first > 12) != (second > 12):
            formats.append("%d/%m/%Y" if first > 12 else "%m/%d/%Y")
    for fmt in formats:
        try:
            return datetime.strptime(value.replace(",", ""), fmt).date()
        except ValueError:
            continue
    return None


def deadline_values(quote: str):
    if not TIMING.search(quote):
        return
    for match in EXPLICIT_DATE.finditer(quote):
        calendar = _date(match[0])
        yield "explicit_date" if calendar else "unresolved", match[0], None, calendar
    recurring = RECURRING.search(quote)
    if recurring and not (recurring[0].casefold() == "monthly" and MONEY.search(quote)):
        yield "recurring", recurring[0], None, None
    for match in RELATIVE.finditer(quote):
        reference = REFERENCE.search(match[0])
        yield "relative_duration", match[0], reference[0] if reference else None, None
    if unresolved := UNRESOLVED.search(quote):
        yield "unresolved", unresolved[0], None, None


def financial_values(quote: str):
    qualifier = CONDITION.search(quote)
    if PENALTY.search(quote):
        kind = "penalty"
    elif re.search(r"\breimburs\w*\b", quote, re.I):
        kind = "reimbursement_limit"
    elif re.search(r"\b(?:contract value|contract price|total contract|project contract is valued)\b", quote, re.I):
        kind = "contract_value"
    elif re.search(r"\b(?:fees?|charges?)\b", quote, re.I):
        kind = "fee"
    elif _is_payment(quote):
        kind = "payment_term"
    elif re.search(r"\b(?:limit|threshold|cap|at least|up to|exceeds)\b", quote, re.I):
        kind = "financial_threshold"
    else:
        return
    matches = list(MONEY.finditer(quote)) + list(PERCENT.finditer(quote))
    if not matches and kind in {"payment_term", "penalty"}:
        yield kind, None, qualifier[0] if qualifier else None
    for match in matches:
        yield kind, match[0], qualifier[0] if qualifier else None


def _is_payment(quote: str) -> bool:
    return bool(PAYMENT.search(quote) and (not LEAVE.search(quote) or LEAVE_PAYMENT.search(quote)))


def clause_findings(evidence: Evidence, operations: tuple[AnalysisOperation, ...]):
    quote = evidence.quote
    if MODEL_INSTRUCTION.search(quote):
        return
    cited = (evidence,)
    obligation = fields(quote)
    for operation in operations:
        if operation == AnalysisOperation.OBLIGATIONS and obligation:
            yield Obligation(title="Required action", description=quote, evidence=cited, verification_status="verified", **obligation)
        elif operation == AnalysisOperation.RESPONSIBILITIES and obligation and obligation["responsible_party"]:
            yield Responsibility(title="Stated responsibility", description=quote, evidence=cited, verification_status="verified", **obligation)
        elif operation == AnalysisOperation.DEADLINES:
            for kind, wording, reference, calendar in deadline_values(quote):
                yield Deadline(title="Deadline or period", description=quote, evidence=cited,
                               verification_status="needs_review" if kind == "unresolved" else "verified",
                               kind=kind, deadline_text=wording, calendar_date=calendar, reference_text=reference)
        elif operation == AnalysisOperation.FINANCIAL:
            for kind, amount, condition in financial_values(quote):
                yield FinancialRequirement(title=kind.replace("_", " ").title(), description=quote, evidence=cited,
                                           verification_status="verified", kind=kind,
                                           amount_text=amount, conditions=condition)
        elif operation == AnalysisOperation.RISKS:
            yield from risks(evidence, obligation)


def risks(evidence, obligation):
    quote = evidence.quote
    candidates = []
    if PENALTY.search(quote):
        candidates.append(("explicit_penalty", "The passage states a penalty or late fee.", "stated_term"))
    if LIABILITY.search(quote):
        candidates.append(("explicit_liability", "The passage contains liability or indemnity wording.", "stated_term"))
    if _is_payment(quote) and re.search(r"\b(?:only|conditional|subject to|provided that|contingent)\b", quote, re.I) and CONDITION.search(quote):
        candidates.append(("conditional_payment", "The passage attaches a condition to payment.", "stated_term"))
    if UNRESOLVED.search(quote) and TIMING.search(quote):
        candidates.append(("ambiguous_deadline", "The quoted timing leaves a deadline unresolved.", "interpretation"))
    if obligation and obligation["responsible_party"] is None:
        candidates.append(("unclear_responsibility", "This quoted requirement does not name a clear actor.", "interpretation"))
    for category, description, basis in candidates:
        yield RiskIndicator(
            title=category.replace("_", " ").title(), description=description,
            category=category, basis=basis, evidence=(evidence,),
            verification_status="needs_review" if basis == "interpretation" else "verified",
        )


def paired_risks(evidence: list[Evidence]):
    numeric_clauses = {}
    requirement_clauses = {}
    for source in evidence:
        quote = source.quote.casefold()
        tokens = NUMERICAL.findall(quote)
        if tokens and all(DECIMAL_NOTATION.fullmatch(value) for value in tokens) and (
            MODAL.search(quote) or MONEY.search(quote) or TIMING.search(quote)
        ):
            numbers = tuple(Decimal(value.replace(",", "")) for value in tokens)
            template = NUMERICAL.sub("#", quote)
            prior = numeric_clauses.get(template)
            if prior and prior[0] != numbers:
                yield RiskIndicator(
                    title="Potentially inconsistent values", description="Closely matching clauses state different values.",
                    category="inconsistent_values", basis="interpretation", verification_status="needs_review",
                    evidence=(prior[1], source),
                )
            else:
                numeric_clauses[template] = (numbers, source)
        modals = list(re.finditer(r"\b(?:must|shall)(?: not)?\b", quote))
        if len(modals) == 1:
            marker = modals[0]
            template = quote[:marker.start()] + "#" + quote[marker.end():]
            negative = marker[0].endswith(" not")
            prior = requirement_clauses.get(template)
            if prior and prior[0] != negative:
                yield RiskIndicator(
                    title="Potentially conflicting requirements",
                    description="Closely matching clauses express opposite requirements.",
                    category="conflicting_requirements", basis="interpretation", verification_status="needs_review",
                    evidence=(prior[1], source),
                )
            else:
                requirement_clauses[template] = (negative, source)

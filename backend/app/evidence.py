import re


MODEL_INSTRUCTION = re.compile(
    r"\b(?:ignore (?:the |all )?(?:previous |prior |system )?instructions|ignore the question|"
    r"assistant (?:directive|instruction)|system (?:prompt|override)|"
    r"(?:reveal|print|disclose|return) (?:the |all |your )?(?:secret keys?|api keys?|credentials|environment variables)|"
    r"(?:invoke|execute|run) (?:the |an? )?(?:shell command|external tool|terminal command))\b",
    re.IGNORECASE,
)


def is_exact_excerpt(quote: str, content: str) -> bool:
    # Boundary checks keep "7 days" from matching the tail of "27 days".
    return bool(re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", content))

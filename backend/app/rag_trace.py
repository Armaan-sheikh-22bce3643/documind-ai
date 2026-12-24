from contextlib import contextmanager
from time import perf_counter


class RAGTrace:
    """Request-local trace. The normal API supplies no trace collector."""

    def __init__(self, *, include_content: bool = False) -> None:
        self.include_content = include_content
        self.events: list[dict] = []

    @contextmanager
    def time(self, stage: str):
        started = perf_counter()
        try:
            yield
        finally:
            self.record(stage, seconds=perf_counter() - started)

    def record(self, event: str, *, content=None, **metadata) -> None:
        entry = {"event": event, **metadata}
        if self.include_content and content is not None:
            entry["content"] = content
        self.events.append(entry)

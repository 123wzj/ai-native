from contextvars import ContextVar
from typing import Callable

model_trace: ContextVar[Callable[[str, dict], None] | None] = ContextVar('model_trace', default=None)


def trace(event: str, data: dict) -> None:
    recorder = model_trace.get()
    if recorder:
        recorder(event, data)

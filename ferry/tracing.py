"""Traces: always saved to SQLite, also sent to Langfuse when its keys are set.

Everything is masked before it is recorded. A tracing problem never stops a run.
"""
import logging
import os
import threading
import time
from contextlib import contextmanager

from . import config  # noqa: F401  (loads .env)
from .privacy import mask
from .store import Store

log = logging.getLogger(__name__)
OBSERVATION_TYPES = {"step": "chain", "tool": "tool", "model": "generation", "user": "span"}
_depth = threading.local()
_client = None


def langfuse_client():
    global _client
    if _client is None:
        _client = False
        if os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"):
            try:
                from langfuse import Langfuse
                _client = Langfuse()
            except Exception:
                log.warning("Langfuse could not start; traces stay local.", exc_info=True)
    return _client or None


def flush():
    if client := langfuse_client():
        try:
            client.flush()
        except Exception:
            log.warning("Langfuse flush failed.", exc_info=True)


class Span:
    def __init__(self):
        self.output = None
        self.model = None
        self.tokens_in = 0
        self.tokens_out = 0


class Tracer:
    def __init__(self, store: Store, run_id: str):
        self.store, self.run_id = store, run_id

    @contextmanager
    def span(self, kind: str, name: str, input=None):
        span, started = Span(), time.perf_counter()
        observation, context = self._start(kind, name, input)
        status, error = "ok", None
        _depth.value = getattr(_depth, "value", 0) + 1
        try:
            yield span
        except BaseException as err:
            # LangGraph pauses by raising; that is not a failure.
            if type(err).__name__ != "GraphInterrupt":
                status, error = "error", f"{type(err).__name__}: {err}"
            else:
                status = "waiting"
            raise
        finally:
            _depth.value -= 1
            detail = mask({"input": input, "output": span.output, "error": error, "model": span.model})
            self.store.log(self.run_id, kind, name, status, detail,
                           int((time.perf_counter() - started) * 1000), span.tokens_in, span.tokens_out)
            self._finish(observation, context, span, detail, status)

    def event(self, kind: str, name: str, detail=None):
        self.store.log(self.run_id, kind, name, "ok", mask({"input": None, "output": detail}))
        observation, context = self._start(kind, name, detail)
        self._finish(observation, context, Span(), {"output": mask(detail), "error": None}, "ok")

    def _start(self, kind, name, input):
        client = langfuse_client()
        if not client:
            return None, None
        try:
            kwargs = {"name": name, "as_type": OBSERVATION_TYPES.get(kind, "span"), "input": mask(input)}
            if not getattr(_depth, "value", 0):
                kwargs["trace_context"] = {"trace_id": client.create_trace_id(seed=self.run_id)}
            context = client.start_as_current_observation(**kwargs)
            return context.__enter__(), context
        except Exception:
            log.warning("Langfuse span failed.", exc_info=True)
            return None, None

    def _finish(self, observation, context, span, detail, status):
        if context is None:
            return
        try:
            extra = {}
            if span.model:
                extra = {"model": span.model,
                         "usage_details": {"input": span.tokens_in, "output": span.tokens_out}}
            observation.update(output=detail.get("output"), level="ERROR" if status == "error" else "DEFAULT",
                               status_message=detail.get("error"), **extra)
            context.__exit__(None, None, None)
        except Exception:
            log.warning("Langfuse span failed.", exc_info=True)

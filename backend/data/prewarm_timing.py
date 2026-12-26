"""Measure cold provider calls only inside a background tile job."""
from contextvars import ContextVar
import time

samples = ContextVar("prewarm_samples", default=None)


def measured(provider, fn, *args, **kwargs):
    active = samples.get()
    if active is None:
        return fn(*args, **kwargs)
    start = time.monotonic()
    try:
        return fn(*args, **kwargs)
    finally:
        active.append((provider, time.monotonic() - start))

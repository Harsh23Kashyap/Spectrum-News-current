"""Collect finished source results without waiting for slow workers at exit."""
from concurrent.futures import wait


def collect_ready(jobs, timeout):
    """Return ready items and per-source errors; queued work is cancelled.

    Running threads cannot be interrupted. Their provider-level I/O timeouts
    still apply, but their eventual results never mutate this return value.
    """
    done, pending = wait(jobs, timeout=timeout)
    items, errors = [], {}
    for future in done:
        try:
            items += future.result()
        except Exception as exc:
            errors[jobs[future]] = type(exc).__name__
    for future in pending:
        future.cancel()
        errors[jobs[future]] = "TimeoutError"
    return items, errors

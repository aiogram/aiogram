"""Memory probes: tracemalloc for one call, current process RSS, native allocations (R04)."""

from __future__ import annotations

import ctypes
import gc
import importlib
import os
import statistics
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

try:
    import tracemalloc
except ImportError:  # PyPy has no tracemalloc: its fields stay null
    tracemalloc = None  # type: ignore[assignment]


def traced(call: Callable[[], Any]) -> dict[str, int | None]:
    """tracemalloc peak and retained bytes of one call, the result still held when read."""
    if tracemalloc is None:
        return {"peak": None, "retained": None}
    gc.collect()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        result = call()
        current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    del result
    return {"peak": peak - before, "retained": current - before}


class _RusageInfoV2(ctypes.Structure):
    """``struct rusage_info_v2`` of ``<sys/resource.h>`` up to ``ri_phys_footprint``, padded."""

    _fields_ = [  # noqa: RUF012  ctypes layout
        ("uuid", ctypes.c_uint8 * 16),
        *(
            (name, ctypes.c_uint64)
            for name in (
                "user_time",
                "system_time",
                "pkg_idle_wkups",
                "interrupt_wkups",
                "pageins",
                "wired_size",
                "resident_size",
                "phys_footprint",
            )
        ),
        ("rest", ctypes.c_uint64 * 40),  # the rest of v2 (and more), never read
    ]


RUSAGE_INFO_V2 = 2


def phys_footprint() -> int | None:
    """macOS current footprint (what Activity Monitor shows): falls when memory is freed."""
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    except OSError:
        return None
    info = _RusageInfoV2()
    if libc.proc_pid_rusage(os.getpid(), RUSAGE_INFO_V2, ctypes.byref(info)) != 0:
        return None
    return int(info.phys_footprint)


def rss() -> dict[str, Any]:
    """Current RSS and peak RSS (``ru_maxrss``), both in bytes.

    Current is ``/proc/self/statm`` on Linux and ``phys_footprint`` on macOS (gate.toml
    ``[memory]``); elsewhere only the peak is known.
    """
    current = peak = shared = None
    source = None
    try:
        statm = Path("/proc/self/statm").read_text("ascii")
    except OSError:
        if sys.platform == "darwin":
            current = phys_footprint()
            source = "phys_footprint" if current is not None else None
    else:
        pages = [int(v) * os.sysconf("SC_PAGE_SIZE") for v in statm.split()[1:3]]
        current, shared = pages  # shared: the file-backed part of current
        source = "statm"
    try:
        import resource
    except ImportError:  # Windows: not a target, RSS fields stay null
        pass
    else:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak *= 1 if sys.platform == "darwin" else 1024  # bytes on macOS, KiB elsewhere
    return {
        "current": current,
        "shared": shared,
        "peak": peak,
        "source": source or ("ru_maxrss" if peak is not None else None),
        "alloc_stats": alloc_stats(),
    }


def rss_value(reading: dict[str, Any]) -> int | None:
    """The figure to compare: current RSS where readable, peak RSS otherwise."""
    return reading["current"] if reading["current"] is not None else reading["peak"]


def core() -> Any:
    """The side's ``aiogram._core``, or None (a 3.x tree, or no built extension)."""
    try:
        return importlib.import_module("aiogram._core")
    except ImportError:
        return None


def alloc_stats() -> list[int] | None:
    """``[live, peak]`` native bytes from an ``alloc-stats`` build of ``aiogram._core``."""
    read = getattr(core(), "_alloc_stats", None)  # private, exists only with the feature
    return list(read()) if read else None


def growth(series: list[int | None], interval_s: float, window_s: float) -> dict[str, Any]:
    """RSS growth over the last ``window_s`` (gate ``memory.sustained-gc``).

    ``growth`` is the least-squares slope over the window times its length, relative to the
    reading at its start: steady growth counts, one noisy reading does not. ``monotonic`` says
    whether no reading in the window fell.
    """
    points = max(2, round(window_s / interval_s) + 1)  # 300 s / 10 s: 31 readings, both ends
    window = [v for v in series[-points:] if v is not None]
    if len(window) < 2 or not window[0]:  # noqa: PLR2004  a slope needs two points
        return {"growth": None, "monotonic": None, "readings": len(window)}
    xs = [i * interval_s for i in range(len(window))]
    slope = statistics.linear_regression(xs, window).slope
    return {
        "growth": slope * xs[-1] / window[0],
        "monotonic": all(b >= a for a, b in zip(window, window[1:], strict=False)),
        "readings": len(window),
    }

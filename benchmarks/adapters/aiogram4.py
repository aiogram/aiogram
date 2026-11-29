"""aiogram 4.0 adapter (B-02): the native side of the B gate workloads.

The A-05 cases still use the 3.x API, which dev-4.x ships unchanged next to the spike, so the
functions they call are the 3.x adapter's. The gate workloads (``benchmarks/cases/gate.py``) call
only ``GATE``: the spike plans (B-04..B-12) add the native hooks there as they land, and a
workload with an absent hook reports ``missing``. A 3.x function never stands in for a hook.

Hook names and signatures are those of ``aiogram3.GATE``; ``cases/gate.py`` lists which
workload needs which.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from benchmarks.adapters.aiogram3 import *  # noqa: F403  the A-05 cases run on the 3.x API

GATE: dict[str, Callable[..., Any]] = {}

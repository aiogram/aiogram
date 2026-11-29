from __future__ import annotations

from aiogram.dispatcher.router import Router


def detach_router(router: Router) -> Router:
    """
    Return ``router`` unchanged; kept for test code written for 3.x.

    In 3.x a :class:`~aiogram.dispatcher.router.Router` could have one parent for its whole
    lifetime, so a module-level ``router = Router()`` could be included only once per process and
    this cleared its parent. A router may now be included in several dispatchers, so a fresh
    dispatcher per test can include it directly.
    """
    return router

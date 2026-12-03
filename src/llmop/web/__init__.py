"""The admin surface: the JSON admin API (``/admin/api/*``) and the admin page (``/``).
Local listener only; see :mod:`llmop.web.admin` and docs/ADMIN_API.md."""

from .admin import build_admin_router
from .throttle import LoginThrottle

__all__ = ["build_admin_router", "LoginThrottle"]

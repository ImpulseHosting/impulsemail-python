from __future__ import annotations

from typing import Any, Mapping, Optional


class ImpulseMailError(Exception):
    """Structured error raised for non-2xx API responses or transport failures."""

    def __init__(
        self,
        message: str,
        status_code: int = 0,
        error_code: str = "api_error",
        detail: str = "",
        body: Any = None,
        headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail
        self.body = body
        self.headers: dict[str, str] = {k.lower(): str(v) for k, v in (headers or {}).items()}
        ra = self.headers.get("retry-after", "").strip()
        self.retry_after: Optional[int] = int(ra) if ra.isdigit() else None

"""Provide logging config application functionality."""

import json
import logging
import re
import sys
import traceback
from copy import copy
from datetime import datetime, timezone
from typing import Any

from app.core.observability import request_id_context


_HANDLER_MARKER = "_campusloop_structured_handler"
_SENSITIVE_KEY = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|private[_-]?key|authorization|"
    r"user[_-]?id|uid|email|device[_-]?id|event[_-]?id|report[_-]?id|"
    r"image[_-]?id|campus[_-]?id)",
    re.IGNORECASE,
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]+")
_SENSITIVE_ASSIGNMENT = re.compile(
    r"""(?i)(["']?(?:password|passwd|secret|access[_-]?token|id[_-]?token|"""
    r"""fcm[_-]?token|token|api[_-]?key|private[_-]?key|authorization|"""
    r"""x-api-key|user[_-]?id|uid|email|device[_-]?id|event[_-]?id|"""
    r"""report[_-]?id|image[_-]?id|campus[_-]?id)["']?\s*[:=]\s*)"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,;&]+)"""
)
_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA )?PRIVATE KEY-----.*?"
    r"-----END (?:RSA |EC |DSA )?PRIVATE KEY-----",
    re.DOTALL,
)


def redact_sensitive(value: Any) -> Any:
    """Perform the redact sensitive operation."""
    if isinstance(value, dict):
        return {
            str(key): (
                "[REDACTED]"
                if _SENSITIVE_KEY.search(str(key))
                else redact_sensitive(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, str):
        value = _PRIVATE_KEY.sub("[REDACTED_PRIVATE_KEY]", value)
        value = _BEARER.sub("Bearer [REDACTED]", value)
        value = _SENSITIVE_ASSIGNMENT.sub(
            r"\1[REDACTED]",
            value,
        )
        return value
    return value


def _safe_exception_summary(exc_info: Any) -> str:
    """Perform the safe exception summary operation."""
    exception_type, _, tb = exc_info
    frames = traceback.extract_tb(tb)[-5:]
    location = (
        " <- ".join(f"{frame.name}:{frame.lineno}" for frame in frames) or "unknown"
    )
    return f"{exception_type.__name__} at {location}"


class JsonFormatter(logging.Formatter):
    """Represent JsonFormatter data and behavior."""

    def format(self, record: logging.LogRecord) -> str:
        """Perform the format operation."""
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": redact_sensitive(record.getMessage()),
        }
        request_id = getattr(record, "request_id", None) or request_id_context.get()
        if request_id:
            payload["request_id"] = request_id
        if isinstance(getattr(record, "metrics", None), dict):
            payload["metrics"] = redact_sensitive(record.metrics)
        if record.exc_info:
            payload["exception"] = _safe_exception_summary(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class DevelopmentFormatter(logging.Formatter):
    """Represent DevelopmentFormatter data and behavior."""

    def format(self, record: logging.LogRecord) -> str:
        """Perform the format operation."""
        record = copy(record)
        record.msg = redact_sensitive(record.getMessage())
        record.args = ()
        request_id = getattr(record, "request_id", None) or request_id_context.get()
        if request_id:
            record.msg = f"{record.msg} request_id={request_id}"
        if isinstance(getattr(record, "metrics", None), dict):
            record.msg = (
                f"{record.msg} metrics="
                f"{json.dumps(redact_sensitive(record.metrics), sort_keys=True)}"
            )
        if record.exc_info:
            record.exc_text = _safe_exception_summary(record.exc_info)
        return super().format(record)

    def formatException(self, ei: Any) -> str:
        """Perform the formatException operation."""
        return _safe_exception_summary(ei)


def configure_logging(
    *,
    app_env: str,
    log_level: str = "INFO",
) -> None:
    """Perform the configure logging operation."""
    root = logging.getLogger()

    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            root.removeHandler(handler)
            handler.close()

    level = getattr(logging, log_level.upper(), logging.INFO)
    root.setLevel(level)

    stream = sys.stderr
    handler = logging.StreamHandler(stream)
    setattr(handler, _HANDLER_MARKER, True)

    if app_env == "production":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            DevelopmentFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )

    handler.setLevel(level)
    root.addHandler(handler)

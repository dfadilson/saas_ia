import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any


_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_SECRET_VALUE_RE = re.compile(
    r"(?i)(authorization|access[_-]?token|refresh[_-]?token|password|"
    r"secret|api[_-]?key|service[_-]?role[_-]?key|supabase_[a-z0-9_]*(?:key|secret)|"
    r"gemini[_-]?api[_-]?key|evolution[_-]?api[_-]?global[_-]?key)"
    r"(\s*[=:]\s*)[^\s,;]+"
)
_PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d ().-]{8,}\d(?!\w)")


def _mask_phone(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    return f"***{digits[-4:]}" if len(digits) >= 10 else "[PHONE]"


def _redact(value: str) -> str:
    value = _BEARER_RE.sub("Bearer [REDACTED]", value)
    value = _JWT_RE.sub("[JWT]", value)
    value = _SECRET_VALUE_RE.sub(r"\1\2[REDACTED]", value)
    return _PHONE_RE.sub(_mask_phone, value)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": _redact(record.getMessage()),
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Discard interpolation arguments after sanitizing the rendered message.
        record.msg = _redact(record.getMessage())
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        return True


def configure_logging() -> None:
    root = logging.getLogger()
    if not any(getattr(handler, "_petshop_json_handler", False) for handler in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        handler.addFilter(RedactionFilter())
        handler._petshop_json_handler = True  # type: ignore[attr-defined]
        root.addHandler(handler)
    root.setLevel(logging.INFO)

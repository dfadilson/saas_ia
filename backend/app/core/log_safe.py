"""Error text that is safe to log: it never carries customer data.

Database errors (PostgREST `APIError`) put the offending ROW in `details` ("Key (phone_e164)=(+5511...) already exists"),
which is personal data. The `code` and `message` fields describe the failure without values, so they are kept and the rest is dropped.
"""
import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LONG_DIGITS = re.compile(r"\+?\d[\d\s().-]{7,}\d")


def safe_error_detail(exc: BaseException, limit: int = 160) -> str:
    code, message = getattr(exc, "code", None), getattr(exc, "message", None)
    if not isinstance(message, str) or not message.strip():
        return type(exc).__name__  # unknown exception text may hold anything: keep only the class
    text = f"{code}: {message}" if code else message
    text = _LONG_DIGITS.sub("***", _EMAIL.sub("***", " ".join(text.split())))
    return text[:limit]

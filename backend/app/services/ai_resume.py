from datetime import datetime, timedelta

ALLOWED_AUTO_RESUME_MINUTES = (10, 30, 1440)


def should_auto_resume(minutes: int | None, last_activity: datetime | None, now: datetime) -> bool:
    """A chat idle in human handoff returns to the AI after `minutes` without messages; None/0 means never."""
    if not minutes or last_activity is None:
        return False
    return now - last_activity >= timedelta(minutes=minutes)

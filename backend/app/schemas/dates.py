"""Response types for timestamps written as UTC and read back from SQLite."""

from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator


def _restore_utc_offset(value: datetime) -> datetime:
    # SQLite's DateTime storage drops tzinfo. The parsing/receiving code
    # writes UTC; explicitly mark those values so browsers can localize.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


UtcStoredDateTime = Annotated[datetime, AfterValidator(_restore_utc_offset)]

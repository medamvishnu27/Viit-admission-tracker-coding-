import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Source = Literal["website", "whatsapp", "walk_in", "call", "social", "school_visit", "other"]


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    message: str = Field(min_length=1, max_length=1000)
    source: Source = "website"
    region: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=120)
    course_interest: str | None = Field(default=None, max_length=80)
    lang: Literal["en", "te"] | None = None  # the language picked in the chat window (optional)

    @field_validator("message")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("message is empty")
        return v

    @field_validator("phone")
    @classmethod
    def phone_format(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not re.fullmatch(r"\+?[0-9 \-]{7,20}", v):
            raise ValueError("invalid phone number")
        return v

    @field_validator("email")
    @classmethod
    def email_format(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("invalid email")
        return v


class ChatResponse(BaseModel):
    answer: str
    handed_off: bool
    confidence: float | None = None
    sources: list[str] = []
    message_id: int | None = None  # id of the saved answer, used for thumbs up / down
    lang: str = "en"


class FeedbackRequest(BaseModel):
    """Thumbs up / down on one answer. The session id proves the answer belongs to this visitor."""
    session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    message_id: int = Field(gt=0)
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=300)


class ContactRequest(BaseModel):
    """Lets a visitor leave contact details after a hand-off. Does not create a hand-off."""
    session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=120)
    course_interest: str | None = Field(default=None, max_length=80)  # routes the hand-off to that course's counsellor

    @field_validator("phone")
    @classmethod
    def phone_format(cls, v: str | None) -> str | None:
        if not v:
            return None
        if not re.fullmatch(r"\+?[0-9 \-]{7,20}", v):
            raise ValueError("invalid phone number")
        return v

    @field_validator("email")
    @classmethod
    def email_format(cls, v: str | None) -> str | None:
        if not v:
            return None
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("invalid email")
        return v

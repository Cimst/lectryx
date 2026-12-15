from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator


def validate_safe_http_url(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL eksternal wajib menggunakan protokol http:// atau https:// yang valid")
    return cleaned


def normalize_tags(raw: Optional[str]) -> str:
    if not raw:
        return ""
    tokens = []
    for part in str(raw).replace(" ", ",").split(","):
        t = part.strip()
        if not t:
            continue
        if not t.startswith("#"):
            t = f"#{t}"
        if t not in tokens:
            tokens.append(t)
    return ",".join(tokens)


class VaultItemCreatePayload(BaseModel):
    course_id: int = Field(gt=0)
    meeting_no: int = Field(default=1, ge=1, le=16)
    title: str = Field(min_length=2, max_length=200)
    item_type: Literal["FILE", "LINK", "MARKDOWN"]
    external_url: Optional[str] = Field(default=None, max_length=512)
    markdown_content: Optional[str] = Field(default=None, max_length=50000)
    tags: str = Field(default="", max_length=255)

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: str) -> str:
        return v.strip()

    @field_validator("external_url")
    @classmethod
    def check_url(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_http_url(v)

    @field_validator("tags", mode="before")
    @classmethod
    def clean_tags(cls, v) -> str:
        return normalize_tags(v)


class VaultItemPatchPayload(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=200)
    meeting_no: Optional[int] = Field(default=None, ge=1, le=16)
    external_url: Optional[str] = Field(default=None, max_length=512)
    markdown_content: Optional[str] = Field(default=None, max_length=50000)
    tags: Optional[str] = Field(default=None, max_length=255)

    @field_validator("external_url")
    @classmethod
    def check_url(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_http_url(v)

    @field_validator("tags", mode="before")
    @classmethod
    def clean_tags(cls, v):
        if v is None:
            return None
        return normalize_tags(v)

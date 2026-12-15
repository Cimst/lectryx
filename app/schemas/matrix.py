from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.radar import parse_due_datetime
from app.schemas.vault import validate_safe_http_url


class StudyTeamCreatePayload(BaseModel):
    semester_id: int = Field(gt=0)
    course_id: Optional[int] = Field(default=None, gt=0)
    name: str = Field(min_length=2, max_length=150)
    description: Optional[str] = Field(default="", max_length=1000)
    docs_url: Optional[str] = Field(default=None, max_length=512)
    github_url: Optional[str] = Field(default=None, max_length=512)

    @field_validator("course_id", mode="before")
    @classmethod
    def empty_course(cls, v):
        if v in (None, "", "0", 0):
            return None
        return int(v)

    @field_validator("docs_url", "github_url")
    @classmethod
    def check_urls(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_http_url(v)


class TeamLinksPayload(BaseModel):
    docs_url: Optional[str] = Field(default=None, max_length=512)
    github_url: Optional[str] = Field(default=None, max_length=512)

    @field_validator("docs_url", "github_url")
    @classmethod
    def check_urls(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_http_url(v)


class TeamSubtaskCreatePayload(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    pic_user_id: int = Field(gt=0)
    due_date: datetime
    weight: int = Field(default=1, ge=1, le=10)

    @field_validator("due_date", mode="before")
    @classmethod
    def validate_due(cls, v):
        return parse_due_datetime(v)


class TeamSubtaskPatchPayload(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=200)
    pic_user_id: Optional[int] = Field(default=None, gt=0)
    due_date: Optional[datetime] = None
    weight: Optional[int] = Field(default=None, ge=1, le=10)
    is_done: Optional[bool] = None

    @field_validator("due_date", mode="before")
    @classmethod
    def validate_due(cls, v):
        if v is None or v == "":
            return None
        return parse_due_datetime(v)

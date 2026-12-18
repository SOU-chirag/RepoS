"""Request models. Pydantic validates every input before it reaches our logic."""
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from .skills_data import normalize_skill

# Letters, digits and a few symbols needed for names like c++, c#, node.js, ci/cd.
# No ':' or quotes -> a user cannot inject GitHub search qualifiers.
TAG_PATTERN = re.compile(r"^[a-z0-9+#./ _-]{1,30}$")
NAME_PATTERN = re.compile(r"^[\w .'-]+$")
HEX24 = re.compile(r"^[0-9a-fA-F]{24}$")


def _clean_tags(values: List[str], what: str, normalize: bool) -> List[str]:
    cleaned = []
    for raw in values:
        item = re.sub(r"\s+", " ", raw.strip().lower())
        if not item:
            continue
        if not TAG_PATTERN.match(item):
            raise ValueError(f"'{raw[:30]}' is not a valid {what} (use letters, numbers, + # . / - only, max 30 chars)")
        if normalize:
            item = normalize_skill(item)
        if item not in cleaned:
            cleaned.append(item)
    return cleaned


class ProfileInput(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    experience_level: Literal["beginner", "intermediate", "advanced"]
    skills: List[str] = Field(min_length=1, max_length=10)
    interests: List[str] = Field(default_factory=list, max_length=5)
    use_ai_summary: bool = False

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Name must have at least 2 characters")
        if not NAME_PATTERN.match(v):
            raise ValueError("Name may contain only letters, numbers, spaces and . ' -")
        return v

    @field_validator("skills")
    @classmethod
    def check_skills(cls, v: List[str]) -> List[str]:
        cleaned = _clean_tags(v, "skill", normalize=True)
        if not cleaned:
            raise ValueError("Enter at least one skill")
        return cleaned

    @field_validator("interests")
    @classmethod
    def check_interests(cls, v: List[str]) -> List[str]:
        return _clean_tags(v, "interest", normalize=False)


class RecommendationRequest(BaseModel):
    """Body of POST /api/recommendations for a logged-in user.

    Every field is optional: whatever is missing is taken from the user's saved profile, so an empty body
    means "use my saved profile". The same validation rules as ProfileInput apply.
    """
    experience_level: Optional[Literal["beginner", "intermediate", "advanced"]] = None
    skills: Optional[List[str]] = Field(default=None, max_length=10)
    interests: Optional[List[str]] = Field(default=None, max_length=5)
    use_ai_summary: bool = False

    @field_validator("skills")
    @classmethod
    def check_skills(cls, v):
        return None if v is None else _clean_tags(v, "skill", normalize=True)

    @field_validator("interests")
    @classmethod
    def check_interests(cls, v):
        return None if v is None else _clean_tags(v, "interest", normalize=False)


class FeedbackInput(BaseModel):
    profile_id: Optional[str] = None
    run_id: Optional[str] = None
    issue_url: Optional[str] = Field(default=None, max_length=300)
    rating: Optional[int] = Field(default=None, ge=1, le=5)
    helpful: Optional[bool] = None
    comment: str = Field(default="", max_length=500)

    @field_validator("profile_id", "run_id")
    @classmethod
    def check_ids(cls, v):
        if v in (None, ""):
            return None
        if not HEX24.match(v):
            raise ValueError("Invalid id format")
        return v

    @field_validator("issue_url")
    @classmethod
    def check_url(cls, v):
        if v in (None, ""):
            return None
        if not v.startswith("https://github.com/"):
            raise ValueError("issue_url must be a https://github.com/ link")
        return v

    @field_validator("comment")
    @classmethod
    def strip_comment(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def need_some_feedback(self):
        if self.rating is None and self.helpful is None and not self.comment:
            raise ValueError("Please give a rating, a thumbs up/down, or a comment")
        return self

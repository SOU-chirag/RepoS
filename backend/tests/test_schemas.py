import pytest
from pydantic import ValidationError

from app.schemas import FeedbackInput, ProfileInput


def profile(**over):
    data = {"name": "Ravi Kumar", "experience_level": "beginner", "skills": ["python"], "interests": []}
    data.update(over)
    return ProfileInput(**data)


def test_skills_are_lowercased_aliased_and_deduplicated():
    p = profile(skills=["JS", " Python ", "python", "Node.js"])
    assert p.skills == ["javascript", "python", "node"]


@pytest.mark.parametrize("bad", [
    {"name": "A"}, {"name": "<script>"}, {"experience_level": "expert"}, {"skills": []},
    {"skills": ["language:python stars:>1"]}, {"skills": ['py"thon']}, {"skills": ["a"] * 11},
    {"interests": ["x"] * 6}, {"skills": ["   "]},
])
def test_invalid_profiles_rejected(bad):
    with pytest.raises(ValidationError):
        profile(**bad)


def test_c_plus_plus_and_csharp_are_accepted():
    assert profile(skills=["C++", "C#"]).skills == ["c++", "c#"]


def test_feedback_needs_something():
    with pytest.raises(ValidationError):
        FeedbackInput()


def test_feedback_rating_range_and_url_rules():
    with pytest.raises(ValidationError):
        FeedbackInput(rating=6)
    with pytest.raises(ValidationError):
        FeedbackInput(rating=3, issue_url="http://evil.example.com/x")
    with pytest.raises(ValidationError):
        FeedbackInput(rating=3, profile_id="not-an-id")
    assert FeedbackInput(helpful=True, issue_url="https://github.com/a/b/issues/1").helpful is True

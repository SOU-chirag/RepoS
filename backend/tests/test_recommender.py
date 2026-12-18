from app.recommender import Recommender, WEIGHTS
from conftest import make_issue

R = Recommender()
PROFILE = {"name": "A", "experience_level": "beginner", "skills": ["python", "django"], "interests": ["web development"]}


def test_difficulty_beginner_label():
    assert R.estimate_difficulty(make_issue(labels=("good first issue",))) == "Beginner"


def test_difficulty_advanced():
    issue = make_issue(title="Rewrite scheduler for performance", labels=("hard",), body="z" * 2000, comments=10)
    assert R.estimate_difficulty(issue) == "Advanced"


def test_difficulty_default_is_intermediate():
    assert R.estimate_difficulty(make_issue(title="Crash on start", labels=("bug",), body="short")) == "Intermediate"


def test_matching_language_scores_higher_than_other_language():
    py = R.score_issue(PROFILE, make_issue(lang="Python"))
    java = R.score_issue(PROFILE, make_issue(lang="Java", description="", topics=()))
    assert py["match_score"] > java["match_score"]


def test_difficulty_fit_beginner_prefers_beginner_issue():
    easy = R.score_issue(PROFILE, make_issue(labels=("good first issue",)))
    hard = R.score_issue(PROFILE, make_issue(title="Rewrite architecture", labels=("hard",), body="z" * 2000, comments=10))
    assert easy["score_breakdown"]["difficulty_fit"] > hard["score_breakdown"]["difficulty_fit"]
    assert easy["match_score"] > hard["match_score"]


def test_score_is_between_0_and_100_and_breakdown_within_weights():
    rec = R.score_issue(PROFILE, make_issue())
    assert 0 <= rec["match_score"] <= 100
    for part, value in rec["score_breakdown"].items():
        assert 0 <= value <= WEIGHTS[part]


def test_skills_to_learn_excludes_known_skills():
    issue = make_issue(title="Add Docker support", body="We use docker and pytest for testing. Python code.", lang="Python")
    rec = R.score_issue(PROFILE, issue)
    assert "docker" in rec["skills_to_learn"]
    assert "python" not in rec["skills_to_learn"]


def test_java_does_not_match_javascript():
    profile = {**PROFILE, "skills": ["java"], "interests": []}
    js = R.score_issue(profile, make_issue(lang="JavaScript", description="", topics=(), title="Fix button", body="a javascript bug " * 20))
    assert js["score_breakdown"]["skill_match"] == 0


def test_recommend_sorts_descending_and_limits_per_repo():
    issues = [make_issue(i, f"Issue {i}") for i in range(1, 9)]          # all from the same repo
    recs = R.recommend(PROFILE, issues, limit=20, max_per_repo=4)
    assert len(recs) == 4
    scores = [r["match_score"] for r in recs]
    assert scores == sorted(scores, reverse=True)


def test_reasons_are_generated():
    rec = R.score_issue(PROFILE, make_issue())
    assert any("matches your skills" in r for r in rec["reasons"])


# ---------- scikit-learn TF-IDF similarity ----------
def _mk_issue(title, body, lang="Python", topics=()):
    return {"title": title, "body": body, "labels": [], "comments": 1, "number": 1,
            "url": "https://github.com/o/r/issues/1", "updated_at": "2026-12-01T00:00:00Z",
            "repo": {"full_name": "o/r", "url": "https://github.com/o/r", "description": "", "language": lang,
                     "topics": list(topics), "stars": 500}}


def test_tfidf_similarity_ranks_relevant_issue_higher():
    from app.recommender import SKLEARN_AVAILABLE, TextSimilarity
    if not SKLEARN_AVAILABLE:
        return
    profile = {"skills": ["python", "django"], "interests": ["web development"], "experience_level": "beginner"}
    relevant = _mk_issue("Fix django view returning 500", "The django web app view crashes when the python form is empty.")
    unrelated = _mk_issue("Update gradle wrapper", "Bump the gradle wrapper for the android build.", lang="Kotlin")
    sims = TextSimilarity().scores(profile, [relevant, unrelated])
    assert sims[0] == 1.0 and sims[1] < sims[0]
    assert all(0.0 <= s <= 1.0 for s in sims)


def test_tfidf_similarity_handles_empty_input():
    from app.recommender import TextSimilarity
    assert TextSimilarity().scores({"skills": ["python"], "interests": []}, []) == []

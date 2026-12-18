"""GitHub Discovery Agent: finds public repositories that fit the user and ranks them, with reasons.

Reads: profile, goal, excluded repositories.  Tool: GitHub search (GET).  Writes: `candidates` (+ timeline events).
Conditional routing: nothing found -> it is called again once with a broader search; still nothing -> the run ends
with "no_results" (see graph.route_after_discovery).
"""
import re

from ...config import settings
from ...recommender import keyword_hit
from ...skills_data import INTEREST_KEYWORDS, LANGUAGE_SKILLS, TECH_KEYWORDS
from .common import check_cancel, days_since, event, toolbox

AGENT = "Discovery"
# Sweet spot of popularity per level: huge projects are crowded and complex, tiny ones are often inactive.
SWEET_SPOT = {"beginner": (100, 5000), "intermediate": (300, 30000), "advanced": (1000, 10 ** 9)}
COLLECTION = re.compile(r"\b(awesome|curated list|cheat ?sheets?|quizzes|interview questions|roadmap|dotfiles|resources|collection of)\b", re.I)


def score_repo(profile: dict, goal: str, repo: dict) -> dict:
    """Fit of one repository for this person, 0-100, from five transparent parts."""
    skills, interests = profile.get("skills", []), profile.get("interests", [])
    text = " ".join([repo.get("description", ""), " ".join(repo.get("topics", [])), repo.get("language", "")]).lower()
    reasons, parts = [], {}

    user_langs = {LANGUAGE_SKILLS[s] for s in skills if s in LANGUAGE_SKILLS}
    if repo.get("language", "").lower() in user_langs:
        parts["language"] = 35
        reasons.append(f"Written in {repo['language']}, which you know")
    else:
        hits = [s for s in skills if s not in LANGUAGE_SKILLS and keyword_hit(TECH_KEYWORDS.get(s, [s]), text)]
        parts["language"] = min(15, 8 * len(hits))
        if hits:
            reasons.append("Mentions your skills: " + ", ".join(hits[:3]))

    matched = [i for i in interests if keyword_hit(INTEREST_KEYWORDS.get(i, []) + [i], text)]
    parts["interest"] = 20 if matched else 0
    if matched:
        reasons.append("Matches your interest in " + ", ".join(matched[:2]))

    words = [w for w in (goal or "").lower().split() if len(w) > 3]
    goal_hits = [w for w in words if w in text]
    parts["goal"] = round(10 * len(set(goal_hits)) / len(set(words))) if words else 0
    if goal_hits:
        reasons.append("Related to what you asked for")

    age = days_since(repo.get("pushed_at"))
    recency = 15 if age <= 30 else 10 if age <= 90 else 5 if age <= 365 else 0
    low, high = SWEET_SPOT.get(profile.get("experience_level", "beginner"), SWEET_SPOT["beginner"])
    stars = repo.get("stars", 0)
    popularity = 10 if low <= stars <= high else 6 if low / 3 <= stars < low or high < stars <= high * 4 else 2
    parts["health"] = popularity + recency
    if popularity == 10:
        reasons.append(f"A good size for a {profile.get('experience_level', 'beginner')} ({stars:,} stars)")
    elif stars > high:
        reasons.append(f"Very popular ({stars:,} stars): expect more competition and a bigger codebase")
    if age <= 30:
        reasons.append("Active in the last month")
    if COLLECTION.search(repo.get("description", "") + " " + " ".join(repo.get("topics", []))):
        parts["collection"] = -25
        reasons.append("Looks like a list or collection rather than software to change")
    parts["issues"] = round(min(1.0, repo.get("open_issues", 0) / 10) * 10)
    return {"fit_score": max(0, min(100, sum(parts.values()))), "fit_parts": parts, "reasons": reasons}


def discovery_node(state, config):
    check_cancel(config)
    tb = toolbox(config)
    profile, goal = state["profile"], state.get("goal", "")
    round_no = state.get("discovery_round", 0)
    broaden = round_no > 0
    found = tb.github.search_repositories(profile, goal, broaden=broaden, exclude=state.get("excluded_repos", []))
    imported = {r["github"].lower() for r in tb.local.list_ready() if r.get("github")}
    ranked = []
    for repo in found:
        if repo["archived"] or repo["disabled"] or not repo["has_issues"]:
            continue
        scored = {**repo, **score_repo(profile, goal, repo)}
        if repo["full_name"].lower() in imported:
            scored["reasons"].append("Already in your My Repositories")
        ranked.append(scored)
    ranked.sort(key=lambda r: (-r["fit_score"], -r["stars"]))
    top = ranked[: settings.AGENT_MAX_CANDIDATES]
    how = "broader search" if broaden else "search"
    msg = (f"Found {len(found)} repositories in a {how}; {len(top)} fit you best." if top
           else f"The {how} found no suitable repositories.")
    return {"stage": "discovery", "discovery_round": round_no + 1, "candidates": top, "repo_rejected": False,
            "events": [event(AGENT, msg, "info" if top else "warn")]}

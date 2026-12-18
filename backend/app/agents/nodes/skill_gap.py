"""Skill Gap Agent: what does THIS contribution need that the user does not (yet) have?

Pure analysis, no network. Required technologies come from the repository (languages, detected frameworks), the issue text
and the files that would be touched; the user's skills come from their profile PLUS evidence in their own imported
repositories ("you did not list React, but your repository 'shop' uses it").
Conditional routing: if the gap is too large for the user's level, the agent asks for an easier issue
(graph.route_after_skill_gap).
"""
import re

from ...config import settings
from ...recommender import Recommender
from ...repositories.analyzer import detect_language
from ...skills_data import LANGUAGE_SKILLS, LEVELS, TECH_KEYWORDS
from .common import check_cancel, event, toolbox

AGENT = "Skill Gap"

# Official documentation entry points (only links known to be stable). Shown as "start here".
DOCS = {
    "python": ("Python tutorial", "https://docs.python.org/3/tutorial/"),
    "javascript": ("JavaScript guide (MDN)", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide"),
    "typescript": ("TypeScript documentation", "https://www.typescriptlang.org/docs/"),
    "react": ("Learn React", "https://react.dev/learn"),
    "vue": ("Vue guide", "https://vuejs.org/guide/introduction.html"),
    "django": ("Django tutorial", "https://docs.djangoproject.com/en/stable/intro/tutorial01/"),
    "flask": ("Flask documentation", "https://flask.palletsprojects.com/"),
    "fastapi": ("FastAPI tutorial", "https://fastapi.tiangolo.com/tutorial/"),
    "node": ("Learn Node.js", "https://nodejs.org/en/learn"),
    "express": ("Express guide", "https://expressjs.com/en/starter/installing.html"),
    "git": ("Pro Git book", "https://git-scm.com/book/en/v2"),
    "docker": ("Docker get started", "https://docs.docker.com/get-started/"),
    "go": ("A Tour of Go", "https://go.dev/tour/"),
    "rust": ("The Rust Book", "https://doc.rust-lang.org/book/"),
    "mongodb": ("MongoDB manual", "https://www.mongodb.com/docs/manual/"),
    "testing": ("pytest documentation", "https://docs.pytest.org/"),
    "github actions": ("GitHub Actions docs", "https://docs.github.com/en/actions"),
}
GITHUB_FLOW = ("Contributing to a project (GitHub Docs)", "https://docs.github.com/en/get-started/exploring-projects-on-github/contributing-to-a-project")

FRAMEWORK_TO_SKILL = {"react": "react", "vue.js": "vue", "next.js": "next.js", "angular": "angular", "express": "express", "django": "django",
                      "flask": "flask", "fastapi": "fastapi", "mongoose": "mongodb", "tailwind css": "tailwind", "jest": "testing",
                      "pytest": "testing", "vitest": "testing", "mocha": "testing", "docker": "docker", "node": "node"}


def requirements(state) -> dict:
    """{skill: {importance, why}} for this contribution. 'required' = needed to change the code; 'helpful' = good to know."""
    analysis, inv = state["analysis"], state["investigation"]
    need = {}

    def add(skill, importance, why):
        current = need.get(skill)
        if current is None or (importance == "required" and current["importance"] != "required"):
            need[skill] = {"importance": importance, "why": why}

    # languages of the files that would be edited (strongest evidence), otherwise the repository's main language
    touched = {detect_language(h["path"])[0] for h in inv.get("relevant_code", [])} - {None}
    for lang in touched:
        key = lang.lower()
        if key in LANGUAGE_SKILLS or key in TECH_KEYWORDS:
            add(key, "required", f"the code to change is written in {lang}")
    if analysis["languages"] and not touched:
        main = analysis["languages"][0]["name"].lower()
        if main in LANGUAGE_SKILLS:
            add(main, "required", f"{analysis['full_name']} is mainly {analysis['languages'][0]['name']}")
    for fw in analysis["frameworks"]:
        skill = FRAMEWORK_TO_SKILL.get(fw["name"].lower())
        if skill:
            add(skill, "required" if fw["kind"] == "framework" else "helpful", f"{analysis['full_name']} uses {fw['name']}")
    text = " ".join([inv["issue"]["title"], inv["problem_summary"], " ".join(inv["signals"]["identifiers"])]).lower()
    for skill, count in Recommender().technologies_in(text).items():
        if skill not in ("api",):
            add(skill, "helpful", f"mentioned in the issue ({skill})")
    add("git", "helpful", "every contribution is a branch + pull request")
    if analysis["structure"]["has_tests"]:
        add("testing", "helpful", "the project has tests; your change should come with one")
    return need


def skill_gap_node(state, config):
    check_cancel(config)
    tb = toolbox(config)
    profile = state["profile"]
    have_declared = {s.lower() for s in profile.get("skills", [])}
    evidence = tb.local.skill_evidence()
    need = requirements(state)

    have, partial, missing = [], [], []
    for skill, info in sorted(need.items(), key=lambda kv: (kv[1]["importance"] != "required", kv[0])):
        if skill in have_declared:
            have.append({"skill": skill, **info})
        elif skill in evidence["languages"] or skill in evidence["frameworks"]:
            repo_name = evidence["languages"].get(skill) or evidence["frameworks"].get(skill)
            partial.append({"skill": skill, **info, "evidence": f"found in your repository '{repo_name}' (not in your skills list)"})
        else:
            docs = DOCS.get(skill)
            missing.append({"skill": skill, **info, "resource": {"title": docs[0], "url": docs[1]} if docs else None})
    required = [s for s in need.values() if s["importance"] == "required"]
    missing_required = [m for m in missing if m["importance"] == "required"]
    coverage = round(100 * (len(have) + 0.5 * len(partial)) / len(need)) if need else 100
    level = (len(missing_required), len(missing))
    gap_level = "none" if not missing else "small" if level[0] == 0 and level[1] <= 2 else "moderate" if level[0] <= 1 else "large"
    difficulty = (state.get("investigation", {}).get("difficulty") or "Beginner").lower()
    user_level = LEVELS.get(profile.get("experience_level", "beginner"), 0)
    stretch = LEVELS.get(difficulty, 0) - user_level
    too_hard = gap_level == "large" or (gap_level == "moderate" and stretch >= 1)
    reroute = bool(too_hard and not state.get("prefer_easier") and state.get("reselect_count", 0) < settings.AGENT_MAX_RESELECT
                   and len(state.get("shortlist", [])) > 1)
    result = {"have": have, "partial": partial, "missing": missing, "coverage": coverage, "gap_level": gap_level,
              "difficulty": difficulty.capitalize(), "level_stretch": stretch, "too_hard": too_hard, "reroute": reroute,
              "learning_order": [m["skill"] for m in missing_required] + [m["skill"] for m in missing if m["importance"] != "required"],
              "start_here": {"title": GITHUB_FLOW[0], "url": GITHUB_FLOW[1]}}
    events = [event(AGENT, f"Skill coverage {coverage}%: {len(have)} you have, {len(partial)} to confirm, {len(missing)} to learn "
                           f"(gap: {gap_level}).")]
    update = {"stage": "skill_gap", "skill_gap": result}
    if reroute:
        n = state["issue"]["number"]
        update.update({"prefer_easier": True, "reselect_count": state.get("reselect_count", 0) + 1,
                       "excluded_issues": list(dict.fromkeys(state.get("excluded_issues", []) + [n]))})
        events.append(event(AGENT, f"The gap for #{n} is large for your level; looking for an easier issue.", "warn"))
    update["events"] = events
    return update

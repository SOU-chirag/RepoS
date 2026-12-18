"""Contribution Planning Agent: turns everything the other agents found into a personal, step-by-step plan.

The plan is built by CODE from verified facts (the repository's own contribution rules, the files the investigation found,
the user's skill gap), so every command, path and link in it comes from the data. The optional LLM only adds short
"mentor notes". The agent plans; it does not act: forking, branching, committing, commenting and opening the pull
request are steps for the USER to do (or for a later sprint that adds supervised code changes).
"""
import re

from ...config import settings
from ..prompts.planning import SYSTEM_MENTOR, planning_prompt
from .common import check_cancel, event, toolbox

AGENT = "Contribution Planning"
NOTICE = ("RepoLens only read, analysed and planned. It has not changed any code, commented on the issue or opened a pull "
          "request - you do those steps yourself (copy the drafts below).")


def slug(text: str, limit: int = 32) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))[:limit].strip("-") or "change"


def focus_from(feedback: str) -> set:
    """What the user asked for when they requested changes to the draft ('more tests', 'keep it small' ...)."""
    f = (feedback or "").lower()
    out = set()
    if re.search(r"\btests?\b|testing", f):
        out.add("tests")
    if re.search(r"\bdocs?\b|documentation|readme", f):
        out.add("docs")
    if re.search(r"\b(small|simple|minimal|quick|short)\b", f):
        out.add("minimal")
    if re.search(r"\blearn|resource|beginner|explain", f):
        out.add("learning")
    return out


def build_plan(state, focus: set) -> dict:
    a, inv, gap, profile = state["analysis"], state["investigation"], state["skill_gap"], state["profile"]
    issue, full, branch = inv["issue"], state["analysis"]["full_name"], state["analysis"]["default_branch"]
    n = issue["number"]
    steps, risks, questions = [], [], []

    # ---- 1. prepare
    prep = []
    if a["structure"]["contributing"]:
        prep.append(f"Read the contribution guide: https://github.com/{full}/blob/{branch}/{a['structure']['contributing']}")
    else:
        prep.append("The project has no CONTRIBUTING file: read the README and look at a few recently merged pull requests for the expected style.")
    for g in a["guidelines"]:
        prep.append(f"Rule to follow ({g['tag']}): {g['text']}")
    steps.append({"phase": "Prepare", "title": "Understand how this project wants contributions", "details": prep})
    setup = [f"Fork {full} on GitHub and clone YOUR fork (RepoLens does not do this for you)."]
    if a["setup_commands"]:
        setup.append("Commands the README / guide mention (check them before running): " + "; ".join(a["setup_commands"]))
    steps.append({"phase": "Prepare", "title": "Set up the project locally", "details": setup})
    if gap["missing"] and (gap["gap_level"] != "none" or "learning" in focus):
        learn = []
        for m in gap["missing"]:
            res = f" - start with {m['resource']['title']}: {m['resource']['url']}" if m["resource"] else ""
            learn.append(f"{m['skill']} ({m['importance']}): {m['why']}{res}")
        steps.append({"phase": "Prepare", "title": "Fill the skill gaps first", "details": learn})
    if gap["partial"]:
        steps.append({"phase": "Prepare", "title": "Confirm skills you probably have",
                      "details": [f"{p['skill']}: {p['evidence']}" for p in gap["partial"]]})

    # ---- 2. claim / clarify
    claim, clarity = inv["claim"], inv["clarity"]
    draft = (f"Hi! I'd like to work on this issue. I plan to start with "
             f"{inv['relevant_code'][0]['path'] if inv['relevant_code'] else 'the code related to it'} and will keep the change small. "
             f"Is it still available? Thanks!")
    if claim["status"] == "blocked":
        steps.append({"phase": "Claim", "title": "Do not start on this issue", "details": [f"It looks unavailable: {inv['blocker']}. Pick another issue."]})
        risks.append(f"Issue #{n} looks blocked ({inv['blocker']}).")
    elif claim["status"] == "possibly_claimed":
        steps.append({"phase": "Claim", "title": "Check that nobody is already working on it",
                      "details": claim["evidence"] + ["Ask in the issue whether it is still being worked on before you start."]})
        risks.append("Someone may already be working on this issue.")
    else:
        steps.append({"phase": "Claim", "title": "Tell the maintainers you are taking it",
                      "details": ["Post a short comment on the issue (you do this yourself).", f"Draft: {draft}"]})
    if clarity["label"] != "clear":
        for miss in clarity["missing"]:
            questions.append(f"Could you add or confirm: {miss}?")
        steps.append({"phase": "Claim", "title": "Clarify the request before coding",
                      "details": ["The issue text is " + clarity["label"] + "; ask the questions listed below in the issue."]})
        risks.append("The issue is not very detailed - you may implement the wrong thing without asking first.")

    # ---- 3. understand
    code = inv["relevant_code"]
    if code:
        where = "your imported copy of the repository" if inv["code_source"] == "local" else "the project's source files"
        steps.append({"phase": "Understand", "title": "Read the code that matters",
                      "details": [f"Found in {where}:"] + [f"{c['path']} lines {c['start_line']}-{c['end_line']}" + (f" ({c['name']})" if c["name"] else "")
                                                         for c in code[:5]]})
    else:
        keywords = ", ".join(inv["signals"]["identifiers"][:4] + inv["signals"]["files"][:3]) or "the words in the issue title"
        steps.append({"phase": "Understand", "title": "Find where the change belongs",
                      "details": [f"RepoLens could not tell which file this lives in. Search the repository for: {keywords}.",
                                  "Top-level folders: " + ", ".join(a["structure"]["top_dirs"][:6])]})
        risks.append("The location of the code is unknown, so the first step is exploration.")

    # ---- 4. implement
    branch_name = f"issue-{n}-{slug(issue['title'])}"
    impl = [f"Create a branch: {branch_name}"]
    if inv["signals"]["errors"]:
        impl.append("Reproduce the error first: " + inv["signals"]["errors"][0])
    if inv["signals"]["checklist"]:
        impl.append("The issue lists these goals: " + "; ".join(inv["signals"]["checklist"][:4]))
    impl.append("Make the smallest change that solves the issue; leave unrelated clean-ups for another pull request.")
    for note in inv["maintainer_notes"]:
        impl.append(f"Maintainer {note['author']} said: {note['text'][:160]}")
    steps.append({"phase": "Implement", "title": "Make the change on a new branch", "details": impl})

    # ---- 5. test
    test = []
    if a["test_commands"]:
        test.append("Run the project's tests (check the command first): " + "; ".join(a["test_commands"]))
    if a["structure"]["has_tests"]:
        test.append("Add or update a test next to the existing ones in: " + ", ".join(a["structure"]["test_dirs"] or ["the tests folder"]))
    else:
        test.append("The project has no obvious tests: describe how you verified the change by hand in the pull request.")
    if "tests" in focus:
        test.append("Extra focus requested: cover the normal case, an edge case and the failing case from the issue.")
    steps.append({"phase": "Test", "title": "Prove it works", "details": test})
    if "docs" in focus:
        steps.append({"phase": "Test", "title": "Update the documentation", "details": ["Mention the change in the README or docs if users can notice it."]})

    # ---- 6. submit
    pr_title = f"{issue['title'][:90]} (#{n})"
    submit = [f"PR title: {pr_title}", f"PR description: explain what and why, then write \"Fixes #{n}\".",
              "Check the project's rules above (tests, code style, sign-off, changelog) before pushing.",
              "Push to your fork, open the pull request, and answer review comments politely and promptly."]
    steps.append({"phase": "Submit", "title": "Open the pull request", "details": submit})

    if "minimal" in focus:                                   # the user asked for a shorter plan: keep the essentials
        steps = [s for s in steps if s["phase"] in ("Claim", "Implement", "Test", "Submit") or s["title"].startswith("Set up")]
    for i, s in enumerate(steps, 1):
        s["n"] = i
    effort = "light" if gap["gap_level"] in ("none", "small") and clarity["label"] == "clear" else "heavy" if gap["gap_level"] == "large" else "moderate"
    return {"title": f"Contribute to {full}: #{n} {issue['title'][:80]}", "repository": full, "issue_number": n, "issue_title": issue["title"],
            "issue_url": issue["url"], "difficulty": gap["difficulty"], "effort": effort, "steps": steps, "phases": list(dict.fromkeys(s["phase"] for s in steps)),
            "draft_comment": draft if claim["status"] == "open" else None, "branch_name": branch_name, "pr_title": pr_title,
            "pr_description": f"## What\n<describe the change>\n\n## Why\n<link to the problem>\n\nFixes #{n}",
            "risks": risks, "questions_for_maintainers": questions, "missing_skills": [m["skill"] for m in gap["missing"]],
            "clarity": clarity["label"], "notice": NOTICE}


def contribution_planner_node(state, config):
    check_cancel(config)
    tb = toolbox(config)
    feedback = state.get("plan_feedback", "")
    revision = state.get("plan_revisions", 0)
    plan = build_plan(state, focus_from(feedback))
    plan["revision"] = revision
    plan["user_feedback"] = feedback or None
    plan["ai_notes"] = tb.llm.complete(SYSTEM_MENTOR, planning_prompt(state["profile"], plan, feedback), max_tokens=220, max_chars=900)
    msg = (f"Drafted a {len(plan['steps'])}-step plan" + (f" (revision {revision}, using your feedback)" if feedback else "")
           + f"; effort looks {plan['effort']}.")
    return {"stage": "contribution_planning", "plan": plan, "plan_status": "draft", "events": [event(AGENT, msg)]}

"""Human approval checkpoints. Each is a graph node that PAUSES the whole workflow with LangGraph's `interrupt()`; the
state is saved, the run waits (minutes or days, even across a server restart) until the user answers via the API, and then
continues from exactly here with the answer.

    approve_repository  - choose one of the discovered repositories, ask for different ones, or stop
    approve_issue       - choose one of the shortlisted issues, go back to other repositories, or stop
    approve_plan        - accept the plan, ask for a revision (with feedback), or reject it

Because a paused node is run again from its top when it is resumed, nothing before `interrupt()` has side effects.
In "auto" mode the first option is taken without pausing (useful for quick runs and tests).
The service validates every answer against the options that were offered, and the nodes check it once more: a human cannot
steer the agent to a repository or issue that was not on offer.
"""
from langgraph.types import interrupt

from ...config import settings
from ..errors import InvalidDecision
from .common import event, now_iso

AGENT = "Approval"


def _ask(state, payload: dict, default: dict) -> dict:
    if state.get("mode") == "auto":
        return {**default, "feedback": "", "auto": True}
    answer = interrupt(payload)
    return {"decision": str(answer.get("decision", "")), "choice": answer.get("choice"),
            "feedback": str(answer.get("feedback") or "")[:500], "auto": False}


def _record(checkpoint: str, d: dict, state) -> dict:
    return {"checkpoint": checkpoint, "decision": d["decision"], "choice": d.get("choice"), "feedback": d.get("feedback") or None,
            "mode": "auto" if d.get("auto") else "human", "at": now_iso()}


def repository_options(state) -> list:
    return [{"id": c["full_name"], "title": c["full_name"], "url": c["url"], "description": c["description"], "language": c["language"],
             "stars": c["stars"], "open_issues": c["open_issues"], "fit_score": c["fit_score"], "reasons": c["reasons"]}
            for c in state.get("candidates", [])]


def approve_repository_node(state, config):
    options = repository_options(state)
    allowed = ["choose", "reject"] + (["rediscover"] if state.get("discovery_round", 0) < settings.AGENT_MAX_DISCOVERY_ROUNDS + 2 else [])
    d = _ask(state, {"checkpoint": "repository", "message": "Which repository should the agent investigate?",
                     "options": options, "allowed": allowed}, {"decision": "choose", "choice": options[0]["id"]})
    audit = _record("repository", d, state)
    if d["decision"] == "choose":
        match = next((c for c in state["candidates"] if c["full_name"] == d.get("choice")), None)
        if match is None:
            raise InvalidDecision("That repository was not one of the options.")
        return {"repo": match, "repo_rejected": False, "last_decision": d, "approvals": [audit],
                "events": [event(AGENT, f"{'Auto-selected' if d['auto'] else 'You chose'} {match['full_name']}.")]}
    if d["decision"] == "rediscover" and "rediscover" in allowed:
        return {"repo": None, "candidates": [], "last_decision": d, "approvals": [audit],
                "excluded_repos": list(dict.fromkeys(state.get("excluded_repos", []) + [o["id"] for o in options])),
                "events": [event(AGENT, "You asked for different repositories.")]}
    if d["decision"] == "reject":
        return {"cancelled": True, "last_decision": d, "approvals": [audit], "events": [event(AGENT, "You stopped the run.")]}
    raise InvalidDecision("Unknown decision for this checkpoint.")


def issue_options(state) -> list:
    return [{"id": str(s["number"]), "title": f"#{s['number']} {s['title']}", "url": s["url"], "difficulty": s["difficulty"],
             "match_score": s["match_score"], "labels": s["labels"], "reasons": s["reasons"], "skills_to_learn": s["skills_to_learn"],
             "summary": s["summary"]} for s in state.get("shortlist", [])]


def approve_issue_node(state, config):
    options = issue_options(state)
    d = _ask(state, {"checkpoint": "issue", "message": f"Which issue of {state['repo']['full_name']} should the agent investigate?",
                     "options": options, "allowed": ["choose", "other_repository", "reject"]},
             {"decision": "choose", "choice": options[0]["id"]})
    audit = _record("issue", d, state)
    if d["decision"] == "choose":
        match = next((s for s in state["shortlist"] if str(s["number"]) == str(d.get("choice"))), None)
        if match is None:
            raise InvalidDecision("That issue was not one of the options.")
        return {"issue": match, "last_decision": d, "approvals": [audit],
                "events": [event(AGENT, f"{'Auto-selected' if d['auto'] else 'You chose'} issue #{match['number']}.")]}
    if d["decision"] == "other_repository":
        full = state["repo"]["full_name"]
        return {"repo": None, "repo_rejected": True, "issue": None, "shortlist": [], "last_decision": d, "approvals": [audit],
                "candidates": [c for c in state.get("candidates", []) if c["full_name"] != full],
                "excluded_repos": list(dict.fromkeys(state.get("excluded_repos", []) + [full])),
                "events": [event(AGENT, f"You asked for another repository instead of {full}.")]}
    if d["decision"] == "reject":
        return {"cancelled": True, "last_decision": d, "approvals": [audit], "events": [event(AGENT, "You stopped the run.")]}
    raise InvalidDecision("Unknown decision for this checkpoint.")


def approve_plan_node(state, config):
    revisions = state.get("plan_revisions", 0)
    allowed = ["approve", "reject"] + (["revise"] if revisions < settings.AGENT_MAX_PLAN_REVISIONS else [])
    d = _ask(state, {"checkpoint": "plan", "message": "Do you approve this contribution plan?", "options": [],
                     "allowed": allowed, "plan_title": state["plan"]["title"]}, {"decision": "approve", "choice": None})
    audit = _record("plan", d, state)
    if d["decision"] == "approve":
        return {"plan_status": "approved", "last_decision": d, "approvals": [audit], "events": [event(AGENT, "The plan was approved.")]}
    if d["decision"] == "revise" and "revise" in allowed:
        if not d["feedback"].strip():
            raise InvalidDecision("Tell the agent what to change.")
        return {"plan_feedback": d["feedback"].strip(), "plan_revisions": revisions + 1, "last_decision": d, "approvals": [audit],
                "events": [event(AGENT, "You asked for a revision of the plan.")]}
    if d["decision"] == "reject":
        return {"plan_status": "rejected", "last_decision": d, "approvals": [audit], "events": [event(AGENT, "You rejected the plan.")]}
    raise InvalidDecision("Unknown decision for this checkpoint.")

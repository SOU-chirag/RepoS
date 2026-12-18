"""The shared state every agent reads from and writes to (a LangGraph state schema).

Everything in it is plain JSON-like data (dict / list / str / number / bool), so it can be saved to MongoDB after every
step - that is what lets a run wait days for a human approval, survive a server restart and be resumed or retried.

Lists marked `add` are APPENDED to by every node (nodes return only the new items); all other keys are replaced.
"""
from operator import add
from typing import Annotated, Any, Dict, List, Optional, TypedDict


class AgentState(TypedDict, total=False):
    # ---- the request
    run_id: str
    user_id: str
    profile: Dict[str, Any]              # name, experience_level, skills[], interests[]
    goal: str                            # free text the user typed ("web projects in Python"), may be empty
    mode: str                            # "interactive" (ask for approval) | "auto" (take the first option)

    # ---- Discovery agent
    discovery_round: int
    excluded_repos: List[str]
    candidates: List[Dict[str, Any]]     # ranked repositories offered for approval
    repo: Optional[Dict[str, Any]]       # the repository the user approved
    repo_rejected: bool                  # analysis / shortlist found the repository unsuitable -> pick another

    # ---- Repository Analysis agent
    analysis: Dict[str, Any]

    # ---- Issue Investigation agent
    excluded_issues: List[int]
    reselect_count: int
    prefer_easier: bool
    shortlist: List[Dict[str, Any]]
    issue: Optional[Dict[str, Any]]      # the issue the user approved
    investigation: Dict[str, Any]

    # ---- Skill Gap agent
    skill_gap: Dict[str, Any]

    # ---- Contribution Planning agent
    plan: Dict[str, Any]
    plan_status: str                     # draft | approved | rejected
    plan_revisions: int
    plan_feedback: str

    # ---- control + audit
    stage: str
    last_decision: Dict[str, Any]        # what the human decided at the latest checkpoint
    cancelled: bool
    outcome: str                         # completed | no_results | cancelled | rejected
    approvals: Annotated[List[Dict[str, Any]], add]
    events: Annotated[List[Dict[str, Any]], add]
    warnings: Annotated[List[str], add]


STAGES = ("discovery", "awaiting_repository", "repository_analysis", "issue_shortlist", "awaiting_issue",
          "issue_investigation", "skill_gap", "contribution_planning", "awaiting_plan", "done")

"""The LangGraph workflow. Read the picture first, the code is just the wiring:

    START -> discovery ---(found)--> approve_repository --(chosen)--> repository_analysis --(suitable)--> issue_shortlist
                |  ^                      |  \\--(different repos)--> discovery        |(unsuitable)         |
                |  \\--(none: broaden once) \\--(stop)--> finalize                      v                     v
                \\--(still none)--> finalize                                  approve_repository      approve_issue --(stop)--> finalize
                                                                                                             |(chosen)
          finalize <--(approved / rejected)-- approve_plan <-- contribution_planner <--(ok)-- skill_gap <-- issue_investigation
                                                  \\--(revise: loops back, at most twice)--> contribution_planner
          issue_investigation --(issue blocked)--> issue_shortlist      skill_gap --(gap too large for the level)--> issue_shortlist

Conditional routing lives in the route_* functions (they only read the shared state). Retries: transient GitHub failures are
retried by LangGraph itself (RetryPolicy, exponential back-off); a rate limit is NOT retried - the run stops and can be
retried later by the user. Loops are bounded by counters in the state and by the graph's recursion limit.
"""
import re

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from ..config import settings
from ..github_client import GitHubError, GitHubNotFound, GitHubRateLimitError
from .errors import BudgetExceeded, InvalidDecision, RunCancelled
from .nodes.approvals import approve_issue_node, approve_plan_node, approve_repository_node
from .nodes.common import event
from .nodes.contribution_planner import contribution_planner_node
from .nodes.discovery import discovery_node
from .nodes.issue_investigation import issue_investigation_node, issue_shortlist_node
from .nodes.repository_analysis import repository_analysis_node
from .nodes.skill_gap import skill_gap_node
from .state import AgentState

TRANSIENT = re.compile(r"Could not reach GitHub|GitHub API error 5\d\d", re.I)


def is_transient(exc: Exception) -> bool:
    """Worth another attempt? Network trouble and GitHub 5xx yes; rate limits, 404s, budget, cancel and bad input no."""
    if isinstance(exc, (GitHubRateLimitError, GitHubNotFound, BudgetExceeded, RunCancelled, InvalidDecision)):
        return False
    return isinstance(exc, GitHubError) and bool(TRANSIENT.search(str(exc)))


# ---------------------------------------------------------------- routing (pure functions of the state)
def _next_repository_step(state) -> str:
    if state.get("candidates"):
        return "approve_repository"
    return "discovery" if state.get("discovery_round", 0) < settings.AGENT_MAX_DISCOVERY_ROUNDS else "finalize"


def route_after_discovery(state) -> str:
    return _next_repository_step(state)


def route_after_repository_approval(state) -> str:
    if state.get("cancelled"):
        return "finalize"
    return "repository_analysis" if state.get("repo") else "discovery"            # no repo = "show me different ones"


def route_after_analysis(state) -> str:
    return _next_repository_step(state) if state.get("repo_rejected") else "issue_shortlist"


def route_after_shortlist(state) -> str:
    return "approve_issue" if state.get("shortlist") else _next_repository_step(state)


def route_after_issue_approval(state) -> str:
    if state.get("cancelled"):
        return "finalize"
    if state.get("repo_rejected"):
        return _next_repository_step(state)
    return "issue_investigation" if state.get("issue") else "approve_issue"


def route_after_investigation(state) -> str:
    return "issue_shortlist" if state.get("investigation", {}).get("reroute") else "skill_gap"


def route_after_skill_gap(state) -> str:
    return "issue_shortlist" if state.get("skill_gap", {}).get("reroute") else "contribution_planner"


def route_after_plan_approval(state) -> str:
    return "finalize" if state.get("plan_status") in ("approved", "rejected") else "contribution_planner"


def finalize_node(state, config):
    if state.get("cancelled"):
        outcome, msg = "cancelled", "Run stopped."
    elif state.get("plan_status") == "approved":
        outcome, msg = "completed", "Finished: the plan is approved."
    elif state.get("plan_status") == "rejected":
        outcome, msg = "rejected", "Finished: the plan was rejected."
    else:
        outcome, msg = "no_results", "Finished without a plan: no suitable repository or issue was found."
    return {"stage": "done", "outcome": outcome, "events": [event("Workflow", msg, "info" if outcome == "completed" else "warn")]}


def build_graph(checkpointer):
    retry = RetryPolicy(max_attempts=settings.AGENT_MAX_ATTEMPTS, initial_interval=settings.AGENT_RETRY_SECONDS, backoff_factor=2.0,
                        max_interval=30.0, jitter=False, retry_on=is_transient)
    g = StateGraph(AgentState)
    for name, fn in (("discovery", discovery_node), ("repository_analysis", repository_analysis_node),
                     ("issue_shortlist", issue_shortlist_node), ("issue_investigation", issue_investigation_node),
                     ("skill_gap", skill_gap_node), ("contribution_planner", contribution_planner_node)):
        g.add_node(name, fn, retry_policy=retry)
    g.add_node("approve_repository", approve_repository_node)
    g.add_node("approve_issue", approve_issue_node)
    g.add_node("approve_plan", approve_plan_node)
    g.add_node("finalize", finalize_node)

    g.add_edge(START, "discovery")
    g.add_conditional_edges("discovery", route_after_discovery, ["approve_repository", "discovery", "finalize"])
    g.add_conditional_edges("approve_repository", route_after_repository_approval, ["repository_analysis", "discovery", "finalize"])
    g.add_conditional_edges("repository_analysis", route_after_analysis, ["issue_shortlist", "approve_repository", "discovery", "finalize"])
    g.add_conditional_edges("issue_shortlist", route_after_shortlist, ["approve_issue", "approve_repository", "discovery", "finalize"])
    g.add_conditional_edges("approve_issue", route_after_issue_approval,
                            ["issue_investigation", "approve_issue", "approve_repository", "discovery", "finalize"])
    g.add_conditional_edges("issue_investigation", route_after_investigation, ["skill_gap", "issue_shortlist"])
    g.add_conditional_edges("skill_gap", route_after_skill_gap, ["contribution_planner", "issue_shortlist"])
    g.add_edge("contribution_planner", "approve_plan")
    g.add_conditional_edges("approve_plan", route_after_plan_approval, ["finalize", "contribution_planner"])
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)

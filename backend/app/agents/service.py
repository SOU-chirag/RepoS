"""Runs the agent graph for users: creates runs, executes them in the background, handles human decisions, retries,
cancellation and restarts. One MongoDB document per run (`agent_runs`) holds what the API lists; the full workflow state
lives in the LangGraph checkpoints (`agent_checkpoints`, thread id = run id).

Run status:  queued -> running -> awaiting_approval <-> running -> completed | no_results | rejected
                                 \\-> failed (retry continues from the last checkpoint)      cancelled (any time)
"""
import logging
from typing import Callable, Optional

from langgraph.types import Command

from ..config import settings
from ..github_client import GitHubError, GitHubNotFound, GitHubRateLimitError
from ..store import clean, to_oid, utcnow
from .checkpointer import MongoCheckpointSaver
from .errors import BudgetExceeded, InvalidDecision, RunCancelled
from .graph import build_graph
from .nodes.common import event

log = logging.getLogger("repolens.agents")

ACTIVE = ("queued", "running", "awaiting_approval")
OUTCOME_STATUS = {"completed": "completed", "no_results": "no_results", "cancelled": "cancelled", "rejected": "rejected"}
STATE_KEYS = ("goal", "mode", "profile", "candidates", "repo", "analysis", "shortlist", "issue", "investigation", "skill_gap", "plan",
              "plan_status", "plan_revisions", "approvals", "events", "warnings", "outcome", "reselect_count", "discovery_round")


class AgentApiError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message, self.status_code = message, status_code


class AgentService:
    def __init__(self, db, toolbox_factory: Callable):
        self.db = db
        self.toolbox_factory = toolbox_factory

    @property
    def runs(self):
        return self.db.agent_runs

    # ------------------------------------------------------------ graph plumbing
    def _graph(self):
        return build_graph(MongoCheckpointSaver(self.db))

    def _config(self, run_id: str, user_id: str) -> dict:
        def cancelled() -> bool:
            doc = self.runs.find_one({"_id": to_oid(run_id)}, {"status": 1})
            return doc is None or doc.get("status") == "cancelled"
        return {"configurable": {"thread_id": run_id, "toolbox": self.toolbox_factory(user_id, run_id, cancelled)},
                "recursion_limit": 80}

    # ------------------------------------------------------------ queries
    @staticmethod
    def public(doc: dict) -> dict:
        return {"id": str(doc["_id"]), "status": doc["status"], "stage": doc.get("stage"), "goal": doc.get("goal", ""),
                "mode": doc.get("mode"), "outcome": doc.get("outcome"), "pending_approval": doc.get("pending"),
                "error": doc.get("error"), "summary": doc.get("summary", {}),
                "created_at": clean(doc["created_at"]), "updated_at": clean(doc["updated_at"])}

    def _owned(self, run_id: str, user_id: str) -> dict:
        try:
            doc = self.runs.find_one({"_id": to_oid(run_id), "user_id": to_oid(user_id)})
        except Exception:
            doc = None
        if doc is None:
            raise AgentApiError("Run not found.", 404)
        return doc

    def list_runs(self, user_id: str, limit: int = 30) -> list:
        return [self.public(d) for d in self.runs.find({"user_id": to_oid(user_id)}).sort("created_at", -1).limit(limit)]

    def get_run(self, run_id: str, user_id: str) -> dict:
        doc = self._owned(run_id, user_id)
        out = self.public(doc)
        snapshot = self._graph().get_state({"configurable": {"thread_id": run_id}})
        out["state"] = {k: snapshot.values.get(k) for k in STATE_KEYS if k in snapshot.values}
        return out

    # ------------------------------------------------------------ commands
    def create_run(self, user: dict, payload) -> dict:
        if not settings.AGENTS_ENABLED:
            raise AgentApiError("The agent engine is switched off on this server.", 503)
        uid = to_oid(str(user["_id"]))
        data = {"name": user["name"], "experience_level": payload.experience_level or user.get("experience_level", "beginner"),
                "skills": payload.skills if payload.skills is not None else user.get("skills", []),
                "interests": payload.interests if payload.interests is not None else user.get("interests", [])}
        if not data["skills"]:
            raise AgentApiError("Add at least one skill to your profile first.", 422)
        if self.runs.count_documents({"user_id": uid, "status": {"$in": list(ACTIVE)}}) >= settings.AGENT_MAX_ACTIVE_RUNS:
            raise AgentApiError(f"You already have {settings.AGENT_MAX_ACTIVE_RUNS} agent runs in progress. Finish or cancel one first.", 429)
        if self.runs.count_documents({"user_id": uid}) >= settings.AGENT_MAX_RUNS_PER_USER:
            raise AgentApiError("You have reached the maximum number of saved agent runs. Delete old ones first.", 409)
        goal = "".join(ch for ch in (payload.goal or "") if ch >= " ").strip()[:300]
        now = utcnow()
        doc = {"user_id": uid, "goal": goal, "mode": payload.mode, "profile": data, "status": "queued", "stage": "queued",
               "outcome": None, "pending": None, "error": None, "summary": {}, "created_at": now, "updated_at": now}
        doc["_id"] = self.runs.insert_one(doc).inserted_id
        return doc

    def initial_state(self, doc: dict) -> dict:
        return {"run_id": str(doc["_id"]), "user_id": str(doc["user_id"]), "profile": doc["profile"], "goal": doc["goal"],
                "mode": doc["mode"], "discovery_round": 0, "excluded_repos": [], "excluded_issues": [], "reselect_count": 0,
                "prefer_easier": False, "plan_revisions": 0, "plan_status": "draft", "cancelled": False, "candidates": [],
                "shortlist": [], "approvals": [], "warnings": [], "stage": "discovery",
                "events": [event("Workflow", "Run started" + (f" - goal: {doc['goal']}" if doc["goal"] else "") + ".")]}

    def _claim(self, run_id: str, user_id: str, from_statuses) -> Optional[dict]:
        from pymongo import ReturnDocument
        return self.runs.find_one_and_update(
            {"_id": to_oid(run_id), "user_id": to_oid(user_id), "status": {"$in": list(from_statuses)}},
            {"$set": {"status": "running", "pending": None, "error": None, "updated_at": utcnow()}}, return_document=ReturnDocument.AFTER)

    def start(self, run_id: str, user_id: str) -> None:
        """Background job: first execution of a queued run."""
        doc = self._claim(run_id, user_id, ["queued"])
        if doc:
            self.execute(run_id, user_id, self.initial_state(doc))

    def validate_decision(self, pending: dict, body) -> dict:
        if body.checkpoint and body.checkpoint != pending["checkpoint"]:
            raise AgentApiError(f"The run is waiting at the '{pending['checkpoint']}' checkpoint, not '{body.checkpoint}'.", 409)
        if body.decision not in pending["allowed"]:
            raise AgentApiError("Allowed decisions here: " + ", ".join(pending["allowed"]) + ".", 422)
        choice = body.choice
        if body.decision == "choose":
            if choice not in [o["id"] for o in pending["options"]]:
                raise AgentApiError("Choose one of the offered options.", 422)
        else:
            choice = None
        feedback = (body.feedback or "").strip()
        if body.decision == "revise" and not feedback:
            raise AgentApiError("Tell the agent what to change.", 422)
        return {"decision": body.decision, "choice": choice, "feedback": feedback}

    def decide(self, run_id: str, user_id: str, body) -> dict:
        doc = self._owned(run_id, user_id)
        if doc["status"] != "awaiting_approval" or not doc.get("pending"):
            raise AgentApiError("This run is not waiting for a decision.", 409)
        decision = self.validate_decision(doc["pending"], body)
        claimed = self._claim(run_id, user_id, ["awaiting_approval"])        # atomic: two clicks cannot resume twice
        if claimed is None:
            raise AgentApiError("This run is not waiting for a decision.", 409)
        return {"run": claimed, "input": Command(resume=decision)}

    def retry(self, run_id: str, user_id: str) -> dict:
        doc = self._owned(run_id, user_id)
        if doc["status"] != "failed" or not (doc.get("error") or {}).get("retryable"):
            raise AgentApiError("Only a failed run that can be retried may be retried.", 409)
        claimed = self._claim(run_id, user_id, ["failed"])
        if claimed is None:
            raise AgentApiError("This run cannot be retried now.", 409)
        return {"run": claimed, "input": None}

    def cancel(self, run_id: str, user_id: str) -> dict:
        doc = self._owned(run_id, user_id)
        if doc["status"] not in ACTIVE:
            raise AgentApiError("This run is already finished.", 409)
        self.runs.update_one({"_id": doc["_id"]}, {"$set": {"status": "cancelled", "outcome": "cancelled", "pending": None, "stage": "done",
                                                            "updated_at": utcnow()}})
        return self.public(self.runs.find_one({"_id": doc["_id"]}))

    def delete(self, run_id: str, user_id: str) -> None:
        doc = self._owned(run_id, user_id)
        if doc["status"] == "running":
            raise AgentApiError("Cancel the run before deleting it.", 409)
        MongoCheckpointSaver(self.db).delete_thread(run_id)
        self.runs.delete_one({"_id": doc["_id"]})

    def recover_interrupted(self) -> int:
        """After a server restart: runs that were mid-flight become 'failed, retryable' (their checkpoint is intact)."""
        result = self.runs.update_many({"status": {"$in": ["queued", "running"]}}, {"$set": {
            "status": "failed", "error": {"message": "The server restarted while this run was working. Retry to continue where it stopped.",
                                          "kind": "restart", "retryable": True}, "updated_at": utcnow()}})
        return result.modified_count

    # ------------------------------------------------------------ execution (runs in a background thread)
    def execute(self, run_id: str, user_id: str, graph_input) -> None:
        graph, config = self._graph(), None
        try:
            config = self._config(run_id, user_id)
            for _ in graph.stream(graph_input, config, stream_mode="updates"):
                self._progress(run_id, graph, config)
            self._finish(run_id, graph, config)
        except RunCancelled:
            self.runs.update_one({"_id": to_oid(run_id), "status": {"$ne": "cancelled"}}, {"$set": {"status": "cancelled", "updated_at": utcnow()}})
        except GitHubRateLimitError as exc:
            self._fail(run_id, str(exc), "rate_limit", True)
        except BudgetExceeded as exc:
            self._fail(run_id, str(exc), "budget", True)
        except InvalidDecision as exc:
            self._fail(run_id, exc.message, "decision", False)
        except GitHubNotFound as exc:
            self._fail(run_id, f"GitHub could not find what the agent asked for ({exc}). The repository may have been deleted or made private.",
                       "not_found", False)
        except GitHubError as exc:
            self._fail(run_id, str(exc), "github", True)
        except Exception:
            log.exception("Agent run %s crashed", run_id)
            self._fail(run_id, "The agent hit an unexpected problem. You can retry; if it keeps happening the details are in the server log.",
                       "internal", True)

    def _update(self, run_id: str, fields: dict) -> None:
        """Only touches a run that is still 'running' - a cancel that arrived meanwhile must win."""
        self.runs.update_one({"_id": to_oid(run_id), "status": "running"}, {"$set": {**fields, "updated_at": utcnow()}})

    def _progress(self, run_id: str, graph, config) -> None:
        values = graph.get_state(config).values
        self._update(run_id, {"stage": values.get("stage", "working")})

    def _fail(self, run_id: str, message: str, kind: str, retryable: bool) -> None:
        self._update(run_id, {"status": "failed", "error": {"message": message, "kind": kind, "retryable": retryable, "at": utcnow().isoformat()}})

    def _finish(self, run_id: str, graph, config) -> None:
        snapshot = graph.get_state(config)
        values = snapshot.values
        summary = {"repository": (values.get("repo") or {}).get("full_name"), "issue_number": (values.get("issue") or {}).get("number"),
                   "issue_title": (values.get("issue") or {}).get("title"), "plan_title": (values.get("plan") or {}).get("title")}
        interrupts = [i.value for t in snapshot.tasks for i in t.interrupts]
        if snapshot.next and interrupts:
            pending = interrupts[0]
            self._update(run_id, {"status": "awaiting_approval", "pending": pending, "stage": f"awaiting_{pending['checkpoint']}", "summary": summary})
        elif snapshot.next:
            self._fail(run_id, "The workflow stopped unexpectedly. Retry to continue.", "internal", True)
        else:
            outcome = values.get("outcome", "no_results")
            self._update(run_id, {"status": OUTCOME_STATUS.get(outcome, "completed"), "outcome": outcome, "stage": "done", "summary": summary})

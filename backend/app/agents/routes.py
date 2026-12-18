"""/api/agent - start an agent run, follow it, answer its approval questions.

POST   /api/agent/runs                     start (202); body: goal, mode (interactive|auto), optional skills / interests / experience_level
GET    /api/agent/runs                     my runs
GET    /api/agent/runs/{id}                status + pending question + everything the agents found so far
POST   /api/agent/runs/{id}/decision       answer the question the run is waiting at
POST   /api/agent/runs/{id}/retry          continue a failed run from its last checkpoint
POST   /api/agent/runs/{id}/cancel         stop a run
DELETE /api/agent/runs/{id}                delete a finished run and its saved state
GET    /api/agent/info                     what the engine can do on this server
Every run belongs to one user; someone else's run id answers 404.
"""
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import database
from ..auth.security import get_current_user
from ..config import settings
from ..schemas import RecommendationRequest
from .runtime import default_toolbox_factory
from .service import AgentApiError, AgentService
from .toolbox import AgentLLM

router = APIRouter(prefix="/api/agent", tags=["agent"])


class AgentRunRequest(RecommendationRequest):
    """Same optional skills / interests / level as the recommendations (missing = saved profile) plus a goal and a mode."""
    goal: str = Field(default="", max_length=300)
    mode: Literal["interactive", "auto"] = "interactive"


class DecisionIn(BaseModel):
    checkpoint: Optional[str] = Field(default=None, max_length=30)
    decision: Literal["choose", "rediscover", "other_repository", "approve", "revise", "reject"]
    choice: Optional[str] = Field(default=None, max_length=120)
    feedback: str = Field(default="", max_length=500)


def get_toolbox_factory():
    return default_toolbox_factory


def get_agent_service(factory=Depends(get_toolbox_factory)) -> AgentService:
    return AgentService(database.get_db(), factory)


def register_handlers(app) -> None:
    @app.exception_handler(AgentApiError)
    async def agent_error(request: Request, exc: AgentApiError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@router.get("/info")
def info(user: dict = Depends(get_current_user)):
    return {"enabled": settings.AGENTS_ENABLED, "read_only": True, "llm": AgentLLM().enabled,
            "limits": {"active_runs": settings.AGENT_MAX_ACTIVE_RUNS, "github_requests_per_run": settings.AGENT_MAX_GITHUB_CALLS,
                       "plan_revisions": settings.AGENT_MAX_PLAN_REVISIONS}}


@router.post("/runs", status_code=202)
def start_run(background: BackgroundTasks, payload: AgentRunRequest = AgentRunRequest(), user: dict = Depends(get_current_user),
              service: AgentService = Depends(get_agent_service)):
    doc = service.create_run(user, payload)
    background.add_task(service.start, str(doc["_id"]), str(user["_id"]))
    return {"run": service.public(doc)}


@router.get("/runs")
def list_runs(user: dict = Depends(get_current_user), service: AgentService = Depends(get_agent_service)):
    return {"runs": service.list_runs(str(user["_id"]))}


@router.get("/runs/{run_id}")
def get_run(run_id: str, user: dict = Depends(get_current_user), service: AgentService = Depends(get_agent_service)):
    return {"run": service.get_run(run_id, str(user["_id"]))}


@router.post("/runs/{run_id}/decision", status_code=202)
def decide(run_id: str, body: DecisionIn, background: BackgroundTasks, user: dict = Depends(get_current_user),
           service: AgentService = Depends(get_agent_service)):
    uid = str(user["_id"])
    result = service.decide(run_id, uid, body)
    background.add_task(service.execute, run_id, uid, result["input"])
    return {"run": service.public(result["run"])}


@router.post("/runs/{run_id}/retry", status_code=202)
def retry(run_id: str, background: BackgroundTasks, user: dict = Depends(get_current_user),
          service: AgentService = Depends(get_agent_service)):
    uid = str(user["_id"])
    result = service.retry(run_id, uid)
    background.add_task(service.execute, run_id, uid, result["input"])
    return {"run": service.public(result["run"])}


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: str, user: dict = Depends(get_current_user), service: AgentService = Depends(get_agent_service)):
    return {"run": service.cancel(run_id, str(user["_id"]))}


@router.delete("/runs/{run_id}")
def delete(run_id: str, user: dict = Depends(get_current_user), service: AgentService = Depends(get_agent_service)):
    service.delete(run_id, str(user["_id"]))
    return {"deleted": True}

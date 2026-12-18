"""/api/assistant - chat with the code of one of your repositories.

GET    /api/assistant/info                                          what the assistant can do on this server
GET    /api/assistant/repositories/{repo}/conversations             my conversations about this repository
POST   /api/assistant/repositories/{repo}/chat                      ask a question {message, conversation_id?} (starts a conversation when none is given)
GET    /api/assistant/repositories/{repo}/review?category=          static review: bugs, smells, security, improvements + tasks
GET    /api/assistant/conversations/{id}                            one conversation with all messages
DELETE /api/assistant/conversations/{id}
POST   /api/assistant/conversations/{id}/messages/{mid}/feedback    {rating: up|down|none, comment}
Everything is scoped to the logged-in user: someone else's repository or conversation answers 404.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..auth.security import get_current_user
from ..config import settings
from ..repositories.routes import get_service
from ..repositories.service import RepositoryService
from .retrieval import INTENTS
from .service import SUGGESTIONS, AssistantError, AssistantService

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


class ChatIn(BaseModel):
    message: str = Field(..., max_length=2000)
    conversation_id: Optional[str] = Field(default=None, max_length=40)


class FeedbackIn(BaseModel):
    rating: Literal["up", "down", "none"]
    comment: str = Field(default="", max_length=500)


def get_assistant(service: RepositoryService = Depends(get_service)) -> AssistantService:
    return AssistantService(service.db, service.storage)


def register_handlers(app) -> None:
    @app.exception_handler(AssistantError)
    async def assistant_error(request: Request, exc: AssistantError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@router.get("/info")
def info(user: dict = Depends(get_current_user), assistant: AssistantService = Depends(get_assistant)):
    return {"enabled": True, "llm": assistant.llm_enabled, "intents": list(INTENTS), "suggestions": SUGGESTIONS,
            "max_message_chars": 2000, "history_messages": settings.ASSISTANT_HISTORY_MESSAGES,
            "grounding": "Answers cite code retrieved from your repository; without an LLM they are built directly from that code."}


@router.get("/repositories/{repo_id}/conversations")
def conversations(repo_id: str, user: dict = Depends(get_current_user), assistant: AssistantService = Depends(get_assistant)):
    return {"conversations": assistant.list_conversations(str(user["_id"]), repo_id)}


@router.post("/repositories/{repo_id}/chat")
def chat(repo_id: str, body: ChatIn, user: dict = Depends(get_current_user), assistant: AssistantService = Depends(get_assistant)):
    return assistant.chat(str(user["_id"]), repo_id, body.message, body.conversation_id)


@router.get("/repositories/{repo_id}/review")
def review(repo_id: str, category: Optional[str] = None, user: dict = Depends(get_current_user), assistant: AssistantService = Depends(get_assistant)):
    return assistant.review(str(user["_id"]), repo_id, category)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, user: dict = Depends(get_current_user), assistant: AssistantService = Depends(get_assistant)):
    return {"conversation": assistant.get_conversation(str(user["_id"]), conversation_id)}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, user: dict = Depends(get_current_user), assistant: AssistantService = Depends(get_assistant)):
    return assistant.delete_conversation(str(user["_id"]), conversation_id)


@router.post("/conversations/{conversation_id}/messages/{message_id}/feedback")
def feedback(conversation_id: str, message_id: str, body: FeedbackIn, user: dict = Depends(get_current_user),
             assistant: AssistantService = Depends(get_assistant)):
    return assistant.set_feedback(str(user["_id"]), conversation_id, message_id, body.rating, body.comment)

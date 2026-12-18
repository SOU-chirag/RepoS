"""Helpers shared by the agent nodes."""
from datetime import datetime, timezone
from typing import Callable, Optional

from langchain_core.runnables import RunnableConfig

from ...github_client import GitHubError, GitHubNotFound, GitHubRateLimitError
from ..errors import RunCancelled
from ..toolbox import ToolBox


def toolbox(config: RunnableConfig) -> ToolBox:
    return config["configurable"]["toolbox"]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat() + "Z"


def event(agent: str, message: str, level: str = "info") -> dict:
    """One line of the run's timeline (shown in the UI, saved in the state)."""
    return {"at": now_iso(), "agent": agent, "level": level, "message": message[:400]}


def check_cancel(config: RunnableConfig) -> None:
    if toolbox(config).is_cancelled():
        raise RunCancelled("The run was cancelled.")


def optional(fn: Callable, warnings: list, what: str, default=None):
    """Run an OPTIONAL lookup. A missing file or a failed request becomes a warning, so the run carries on with less
    information. A rate limit is never swallowed: it must stop the run so the user can retry later."""
    try:
        return fn()
    except GitHubRateLimitError:
        raise
    except GitHubNotFound:
        warnings.append(f"{what}: not found")
    except GitHubError as exc:
        warnings.append(f"{what}: could not be read ({str(exc)[:120]})")
    return default


def days_since(iso: Optional[str]) -> int:
    if not iso:
        return 9999
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return max(0, (datetime.now(timezone.utc) - t).days)
    except ValueError:
        return 9999

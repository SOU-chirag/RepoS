"""Everything the nodes need from the outside world, handed to the graph through its run configuration.

Nodes never create GitHub clients, database handles or LLM clients themselves; they receive a ToolBox. That keeps the
agents testable (a test passes a ToolBox with fakes) and puts every external capability in one reviewable place.
"""
from dataclasses import dataclass
from typing import Callable, Optional

from ..config import settings
from ..llm_helper import LLMHelper
from .tools.code_search import CodeSearchTool
from .tools.github_tools import GitHubTools
from .tools.repository_tools import RepositoryTools


class AgentLLM:
    """The optional LLM. `complete` returns None when no LLM is configured or the call failed - callers always have a
    deterministic fallback, so the workflow never depends on it. Its text is only ever STORED AND SHOWN: it is never used
    to pick a tool, a URL or a route."""

    def __init__(self, helper: Optional[LLMHelper] = None):
        self.helper = helper or LLMHelper()

    @property
    def enabled(self) -> bool:
        return bool(settings.AGENT_LLM and self.helper.enabled)

    def complete(self, system: str, user: str, max_tokens: int = 300, max_chars: int = 1500) -> Optional[str]:
        if not self.enabled:
            return None
        text = self.helper.chat(system, user, max_tokens)
        if not text:
            return None
        text = "".join(ch for ch in text if ch == "\n" or ch >= " ").strip()
        return text[:max_chars] or None


@dataclass
class ToolBox:
    github: GitHubTools
    local: RepositoryTools
    code: CodeSearchTool
    llm: AgentLLM
    is_cancelled: Callable[[], bool] = lambda: False

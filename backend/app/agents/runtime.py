"""Builds the ToolBox for a run (real GitHub client with the shared response cache, the user's repositories, the LLM)."""
from .. import database
from ..github_client import get_github_client
from ..repositories.storage import RepoStorage
from ..config import settings
from ..store import MongoStore
from .toolbox import AgentLLM, ToolBox
from .tools.code_search import CodeSearchTool
from .tools.github_tools import GitHubTools
from .tools.repository_tools import RepositoryTools


def default_toolbox_factory(user_id: str, run_id: str, is_cancelled) -> ToolBox:
    db = database.get_db()
    storage = RepoStorage(settings.REPO_STORAGE_DIR)
    client = get_github_client(cache=MongoStore(db))
    return ToolBox(github=GitHubTools(client), local=RepositoryTools(db, storage, user_id),
                   code=CodeSearchTool(db, storage, user_id), llm=AgentLLM(), is_cancelled=is_cancelled)

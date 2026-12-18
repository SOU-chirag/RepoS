"""Exceptions of the agent workflow."""


class AgentError(Exception):
    """Base class."""


class RunCancelled(AgentError):
    """The user cancelled the run while it was executing."""


class BudgetExceeded(AgentError):
    """The run used up its GitHub request budget (protects the shared GitHub rate limit)."""


class InvalidDecision(AgentError):
    """A human decision does not fit the checkpoint the run is waiting at."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code

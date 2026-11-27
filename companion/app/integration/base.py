from abc import ABC, abstractmethod
from typing import Any


class AntigravityAdapter(ABC):
    """Abstract boundary isolating Antigravity-specific integration from the companion."""

    @abstractmethod
    async def health_check(self) -> dict[str, Any]:
        """Return adapter connectivity and bridge capability status."""

    @abstractmethod
    async def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        """List currently known sessions."""

    @abstractmethod
    async def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        """Return metadata and recent conversation messages for a session."""

    @abstractmethod
    async def submit_prompt(self, session_id: str, text: str) -> dict[str, Any]:
        """Submit a prompt to an existing session."""

    @abstractmethod
    async def detect_pending_approvals(self) -> list[dict[str, Any]]:
        """Detect active pending approval requests in the connected Antigravity session."""

    @abstractmethod
    async def resolve_approval(
        self,
        session_id: str,
        approval_id: str,
        decision: str,
        fingerprint: str | None = None,
    ) -> dict[str, Any]:
        """Forward an approve/reject decision to the target session."""

    async def list_models(self, include_menu: bool = True) -> dict[str, Any]:
        """Return the active IDE model and available model options."""
        return {"current": "", "models": []}

    async def select_model(self, model_name: str, effort: str | None = None) -> dict[str, Any]:
        """Switch the active model (and optional thinking effort) in the connected IDE."""
        return {"ok": False, "reason": "Model switching is not supported by this adapter."}

    async def get_live_state(self, session_id: str) -> dict[str, Any]:
        """Return live activity state, label, and streamed messages for an active session."""
        return {"activity_state": "idle", "activity_label": "", "messages": []}

    async def cancel_session(self, session_id: str) -> dict[str, Any]:
        """Request cancellation of an active generation in the given session."""
        return {"ok": False, "reason": "Cancellation is not supported by this adapter."}

    async def list_commands_and_skills(self) -> dict[str, Any]:
        """Return built-in slash commands and locally installed skills."""
        return {"commands": [], "skills": []}

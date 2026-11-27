from typing import Any
from .base import AntigravityAdapter


class StubAntigravityAdapter(AntigravityAdapter):
    """Placeholder adapter used in unit tests or when integration is disabled."""

    async def health_check(self) -> dict[str, Any]:
        return {
            "adapter": "stub",
            "ide_connected": False,
            "bridge_mode": "stub",
            "can_submit_prompt": False,
            "is_live_verified": False,
            "note": "Stub adapter active.",
        }

    async def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        return []

    async def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        return None

    async def submit_prompt(self, session_id: str, text: str) -> dict[str, Any]:
        return {
            "accepted": False,
            "reason": "Stub adapter does not submit prompts.",
        }

    async def detect_pending_approvals(self) -> list[dict[str, Any]]:
        return []

    async def resolve_approval(
        self,
        session_id: str,
        approval_id: str,
        decision: str,
        fingerprint: str | None = None,
    ) -> dict[str, Any]:
        return {
            "applied": False,
            "status": "unsupported",
            "reason": "Stub adapter does not resolve approvals yet.",
        }

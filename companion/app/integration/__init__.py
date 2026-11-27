"""Antigravity-specific integration layer (isolated from core companion)."""

from .antigravity_adapter import AntigravityIdeAdapter
from .base import AntigravityAdapter
from .stub_adapter import StubAntigravityAdapter

__all__ = ["AntigravityAdapter", "AntigravityIdeAdapter", "StubAntigravityAdapter"]

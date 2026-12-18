"""Security policy and tool risk classification."""
from enum import Enum
from typing import Dict, Iterable, Literal, Optional, Set


class RiskLevel(str, Enum):
    """Risk classification for agent tools."""

    READ_ONLY = "read_only"
    WRITE = "write"
    DANGEROUS = "dangerous"


PolicyDecision = Literal["allow", "require_approval", "deny"]

APPROVAL_POLICY_RISKS: Dict[str, Set[RiskLevel]] = {
    "ask": {RiskLevel.WRITE, RiskLevel.DANGEROUS},
    "auto_write": {RiskLevel.DANGEROUS},
    "autopilot": set(),
}


class SecurityPolicy:
    """Evaluates whether a tool call can auto-run, requires HITL approval, or is denied."""

    def __init__(
        self,
        require_approval_for: Optional[Iterable[RiskLevel]] = None,
        blocked_tools: Optional[Iterable[str]] = None,
    ) -> None:
        self.require_approval_for: Set[RiskLevel] = (
            set(require_approval_for)
            if require_approval_for is not None
            else {RiskLevel.WRITE, RiskLevel.DANGEROUS}
        )
        self.blocked_tools: Set[str] = set(blocked_tools or [])

    @classmethod
    def from_settings(cls, mode: Optional[str] = None) -> "SecurityPolicy":
        """Build a SecurityPolicy from the configured approval_mode (or an explicit mode)."""
        if mode is None:
            from app.config import get_settings

            mode = get_settings().approval_mode
        normalized = (mode or "ask").strip().lower()
        risks = APPROVAL_POLICY_RISKS.get(
            normalized, {RiskLevel.WRITE, RiskLevel.DANGEROUS}
        )
        return cls(require_approval_for=risks)

    def evaluate(self, tool_name: str, risk_level: RiskLevel) -> PolicyDecision:
        """Return policy decision for a given tool name and risk level."""
        if tool_name in self.blocked_tools:
            return "deny"
        if risk_level in self.require_approval_for:
            return "require_approval"
        return "allow"

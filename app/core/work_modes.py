"""Per-chat work modes and the security policy derived from mode + worker."""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Optional

from app.security.policy import SecurityPolicy, RiskLevel

WORK_MODES = ("plan", "brief", "guided", "auto")
DEFAULT_WORK_MODE = "guided"

MODE_LABELS = {
    "plan": "Plan",
    "brief": "Brief",
    "guided": "Guided",
    "auto": "Auto",
}


def normalize_mode(value: Optional[str]) -> Optional[str]:
    """Return a valid work mode or None when the value is empty/unknown."""
    if not value:
        return None
    mode = str(value).strip().lower()
    return mode if mode in WORK_MODES else None


def mode_from_approval_policy(approval_mode: Optional[str]) -> str:
    """Map the legacy APPROVAL_MODE setting to the closest work mode."""
    legacy = (approval_mode or "ask").strip().lower()
    if legacy == "autopilot":
        return "auto"
    if legacy == "auto_write":
        return "auto"
    return DEFAULT_WORK_MODE


def default_mode(settings: Any) -> str:
    """Configured default mode, falling back to the legacy approval_mode mapping."""
    return normalize_mode(getattr(settings, "default_mode", "")) or mode_from_approval_policy(
        getattr(settings, "approval_mode", None)
    )


def mode_addendum(mode: str, plan_approved: bool = False) -> str:
    """Prompt text that tells the model how the current work mode behaves."""
    if mode == "plan":
        return (
            "WORK MODE: Plan. You may read files, search, and analyze, but you must NOT "
            "create or edit files, run commands, install anything, or call tools that "
            "change data. Produce a concrete step-by-step plan with the files that would "
            "be touched, then stop and wait for the user to approve it."
        )
    if mode == "brief":
        if not plan_approved:
            return (
                "WORK MODE: Brief. Research the request with read-only tools, then propose "
                "a short plan and task list (bullets, files that will change, checks that "
                "will run) and stop. Do not modify anything until the user presses Start."
            )
        return (
            "WORK MODE: Brief (plan approved). Carry out the approved plan. Ask for "
            "approval before installs, network use, deletes, or edits outside the approved "
            "scope; everything inside the approved scope can proceed."
        )
    if mode == "guided":
        return (
            "WORK MODE: Guided. The first write action needs the user's approval; once "
            "approved, continue within that scope without asking again. Ask again before "
            "installs, network use, deletes, force pushes, or edits outside the workspace."
        )
    if mode == "auto":
        return (
            "WORK MODE: Auto. Keep working through the task without asking for routine "
            "approvals. Pause for approval only before destructive actions: deleting "
            "files, rewriting git history, or force-pushing."
        )
    return ""


_RISKY_SHELL_PATTERNS = (
    re.compile(r"(^|[;&|]\s*|\s)(sudo\s+)?rm\s+(-\S+\s+)*", re.IGNORECASE),
    re.compile(r"\b(rmdir|del|erase|remove-item)\b", re.IGNORECASE),
    re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE),
    re.compile(r"\bgit\s+rebase\b", re.IGNORECASE),
    re.compile(r"\bgit\s+commit\b[^\n]*--amend\b", re.IGNORECASE),
    re.compile(r"\bgit\s+filter-branch\b", re.IGNORECASE),
    re.compile(r"\bgit\s+push\b[^\n]*(\s-f\b|--force\b|--force-with-lease\b)", re.IGNORECASE),
)

_INSTALL_NETWORK_PATTERNS = (
    re.compile(r"\b(pip|pip3|npm|pnpm|yarn|apt|apt-get|brew|apk|uv)\s+(install|add)\b", re.IGNORECASE),
    re.compile(r"\b(curl|wget)\b", re.IGNORECASE),
)


def _shell_command(arguments: Optional[Dict[str, Any]]) -> str:
    if not isinstance(arguments, dict):
        return ""
    for key in ("command", "cmd", "script"):
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def is_risky_shell(arguments: Optional[Dict[str, Any]]) -> bool:
    """True for shell commands that delete, rewrite git history or force-push."""
    command = _shell_command(arguments)
    if not command:
        return False
    return any(pattern.search(command) for pattern in _RISKY_SHELL_PATTERNS)


def is_install_or_network(arguments: Optional[Dict[str, Any]]) -> bool:
    command = _shell_command(arguments)
    if not command:
        return False
    return any(pattern.search(command) for pattern in _INSTALL_NETWORK_PATTERNS)


class ModePolicy(SecurityPolicy):
    """Security policy combining a work mode with the selected worker's limits."""

    def __init__(
        self,
        mode: str = DEFAULT_WORK_MODE,
        worker: str = "general",
        plan_approved: bool = False,
        scope_granted: bool = False,
        worker_read_only: bool = False,
        blocked_tools: Optional[Iterable[str]] = None,
    ) -> None:
        super().__init__(require_approval_for=set(), blocked_tools=blocked_tools)
        self.mode = normalize_mode(mode) or DEFAULT_WORK_MODE
        self.worker = worker or "general"
        self.plan_approved = bool(plan_approved)
        self.scope_granted = bool(scope_granted)
        self.worker_read_only = bool(worker_read_only)
        self.write_approval_granted = False

    def evaluate_call(
        self,
        tool_name: str,
        risk_level: RiskLevel,
        arguments: Optional[Dict[str, Any]] = None,
    ) -> str:
        if tool_name in self.blocked_tools:
            return "deny"
        if self.worker_read_only and risk_level != RiskLevel.READ_ONLY:
            return "deny"

        mode = self.mode
        if mode == "brief" and self.plan_approved:
            mode = "guided"

        if mode == "plan" or (mode == "brief" and not self.plan_approved):
            return "deny" if risk_level != RiskLevel.READ_ONLY else "allow"

        if mode == "guided":
            if risk_level == RiskLevel.READ_ONLY:
                return "allow"
            if risk_level == RiskLevel.DANGEROUS:
                return "require_approval"
            if self.scope_granted or self.write_approval_granted:
                return "allow"
            return "require_approval"

        if mode == "auto":
            if risk_level != RiskLevel.DANGEROUS:
                return "allow"
            if is_risky_shell(arguments) or "delete" in tool_name.lower():
                return "require_approval"
            return "allow"

        return "require_approval" if risk_level != RiskLevel.READ_ONLY else "allow"

    def evaluate(self, tool_name: str, risk_level: RiskLevel) -> str:
        return self.evaluate_call(tool_name, risk_level, None)


def filter_tool_names(
    names: Iterable[str],
    risk_lookup,
    mode: str,
    worker: str = "general",
    plan_approved: bool = False,
    worker_read_only: bool = False,
) -> list:
    """Drop tools the current mode/worker can never run, so the model is not tempted."""
    read_only_only = (
        worker_read_only
        or mode == "plan"
        or (mode == "brief" and not plan_approved)
    )
    if not read_only_only:
        return list(names)
    return [name for name in names if risk_lookup(name) == RiskLevel.READ_ONLY]

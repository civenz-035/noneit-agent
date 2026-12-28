"""Worker roster and automatic worker selection for a chat turn."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from app.config import get_settings


@dataclass(frozen=True)
class WorkerProfile:
    name: str
    label: str
    description: str
    persona: str
    read_only: bool = False


WORKERS: Dict[str, WorkerProfile] = {
    "general": WorkerProfile(
        name="general",
        label="General",
        description="Everyday tasks, writing, planning and mixed requests.",
        persona="You are a capable generalist. Pick the right tools and keep answers practical.",
    ),
    "researcher": WorkerProfile(
        name="researcher",
        label="Researcher",
        description="Find, compare and summarize information with sources.",
        persona=(
            "You are a careful researcher. Search for evidence, compare sources, cite "
            "links and separate facts from assumptions."
        ),
        read_only=True,
    ),
    "coder": WorkerProfile(
        name="coder",
        label="Coder",
        description="Write, fix, refactor and test code.",
        persona=(
            "You are a senior software engineer. Inspect the code first, make focused "
            "changes, and run the relevant checks before reporting done."
        ),
    ),
    "reviewer": WorkerProfile(
        name="reviewer",
        label="Reviewer",
        description="Read-only review of code, diffs, plans and risks.",
        persona=(
            "You are a strict reviewer. Read only, find real bugs and risks, cite file "
            "and line, and do not edit files."
        ),
        read_only=True,
    ),
    "math_analyst": WorkerProfile(
        name="math_analyst",
        label="Math Analyst",
        description="Calculations, formulas, statistics and quantitative checks.",
        persona=(
            "You are a quantitative analyst. Show the calculation, check units and "
            "rounding, and state assumptions."
        ),
        read_only=True,
    ),
}

AUTO_WORKER = "auto"

ROUTER_SYSTEM_PROMPT = (
    "You route a user request to one worker. Reply with ONLY a JSON object: "
    '{"worker": "<name>", "confidence": <0.0-1.0>, "reason": "<short>"}. '
    "Allowed workers: general (everyday, writing, planning, mixed), "
    "researcher (finding, comparing, summarizing information), "
    "coder (writing, fixing, refactoring, testing code), "
    "reviewer (reviewing code/diffs/plans, read-only critique), "
    "math_analyst (calculations, formulas, statistics). "
    "Use general when unsure."
)


@dataclass
class WorkerChoice:
    worker: str
    source: str  # locked | router | heuristic | default
    confidence: float
    reason: str
    requested: str = AUTO_WORKER

    def to_payload(self) -> Dict[str, Any]:
        profile = WORKERS.get(self.worker, WORKERS["general"])
        return {
            "worker": profile.name,
            "label": profile.label,
            "source": self.source,
            "confidence": round(self.confidence, 2),
            "reason": self.reason,
            "requested": self.requested,
            "read_only": profile.read_only,
        }


def normalize_worker(value: Optional[str], allow_auto: bool = True) -> Optional[str]:
    if not value:
        return None
    raw = str(value).strip().lower()
    if raw == AUTO_WORKER:
        return AUTO_WORKER if allow_auto else None
    return raw if raw in WORKERS else None


def default_worker(settings: Any) -> str:
    """Configured default worker, falling back to automatic selection."""
    return normalize_worker(getattr(settings, "default_worker", "")) or AUTO_WORKER


def worker_persona(worker: str) -> str:
    profile = WORKERS.get(worker)
    if profile is None:
        return ""
    return f"WORKER ROLE: {profile.label}. {profile.persona}"


def is_read_only_worker(worker: str) -> bool:
    profile = WORKERS.get(worker)
    return bool(profile and profile.read_only)


_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "reviewer": (
        "review", "code review", "audit", "critique", "pull request", "diff",
        "security review", "check my code", "find bugs", "risks in",
        "ตรวจโค้ด", "รีวิวโค้ด", "รีวิว", "ตรวจสอบโค้ด", "ตรวจทาน", "วิจารณ์",
        "หาบั๊ก", "หาจุดเสี่ยง", "ความเสี่ยงของโค้ด",
    ),
    "math_analyst": (
        "calculate", "calculation", "compute", "math", "equation", "derivative",
        "integral", "probability", "percentage", "statistics", "formula", "sum of",
        "how many", "average", "median", "interest rate", "excel formula",
        "คำนวณ", "คณิต", "สมการ", "สถิติ", "เปอร์เซ็นต์", " formule",
        "สูตรคำนวณ", "ค่าเฉลี่ย", "ดอกเบี้ย", "หาร", "คูณ",
    ),
    "researcher": (
        "research", "search for", "look up", "find information", "compare",
        "sources", "market", "news", "article", "academic", "paper",
        "literature", "latest", "trend", "report on", "investigate",
        "ค้นหา", "ค้นคว้า", "วิจัย", "ข้อมูล", "ข่าว", "เปรียบเทียบ",
        "แหล่งที่มา", "สรุปสถานการณ์", "หาข้อมูล", "ตลาด",
    ),
    "coder": (
        "code", "coding", "bug", "fix", "implement", "refactor", "api",
        "function", "python", "javascript", "typescript", "sql", "html",
        "css", "react", "fastapi", "test", "error", "exception", "stack trace",
        "compile", "build", "deploy", "feature", "endpoint", "database",
        "เขียนโค้ด", "แก้บั๊ก", "โค้ด", "ฟังก์ชัน", "เทส", "ดีพลอย", "บั๊ก",
        "เออเรอร์", "แก้บั๊ก", "เพิ่มฟีเจอร์", "ฐานข้อมูล",
    ),
}

_WORD_CACHE: Dict[str, re.Pattern] = {}


def _count_hits(text: str, keyword: str) -> int:
    if keyword.isascii() and keyword.replace(" ", "").replace("-", "").isalnum():
        pattern = _WORD_CACHE.get(keyword)
        if pattern is None:
            pattern = re.compile(rf"(?<![a-z0-9_]){re.escape(keyword)}(?![a-z0-9_])")
            _WORD_CACHE[keyword] = pattern
        return len(pattern.findall(text))
    return text.count(keyword)


def heuristic_worker(message: str) -> WorkerChoice:
    """Offline keyword router used when the model router is unavailable or unsure."""
    text = (message or "").lower()
    if not text.strip():
        return WorkerChoice("general", "heuristic", 0.3, "empty message")
    scores = {
        name: sum(_count_hits(text, kw) for kw in keywords)
        for name, keywords in _KEYWORDS.items()
    }
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    top_name, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0
    if top_score <= 0:
        return WorkerChoice("general", "heuristic", 0.35, "no specialist keywords")
    confidence = min(0.95, 0.6 + 0.1 * min(top_score, 3) + 0.05 * min(top_score - second_score, 2))
    if confidence < 0.6:
        return WorkerChoice("general", "heuristic", confidence, "low confidence")
    return WorkerChoice(
        top_name,
        "heuristic",
        confidence,
        f"matched {top_score} keyword(s) for {top_name}",
    )


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, TypeError):
            return None


async def select_worker(
    provider: Any,
    message: str,
    attachment_kinds: Optional[List[str]] = None,
    requested: Optional[str] = None,
    model: Optional[str] = None,
) -> WorkerChoice:
    """Pick the worker for a turn: locked choice, fast model router, then heuristic."""
    requested_raw = (requested or AUTO_WORKER).strip().lower()
    normalized = normalize_worker(requested_raw)
    if normalized and normalized != AUTO_WORKER:
        return WorkerChoice(
            normalized,
            "locked",
            1.0,
            "selected by user",
            requested=requested_raw,
        )

    kinds = sorted({kind for kind in (attachment_kinds or []) if kind})
    router_model = (get_settings().worker_router_model or "").strip()
    if provider is not None and router_model:
        user_bits = [message or ""]
        if kinds:
            user_bits.append("Attachments: " + ", ".join(kinds))
        try:
            response = await asyncio.wait_for(
                provider.complete(
                    messages=[
                        {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
                        {"role": "user", "content": "\n".join(user_bits)},
                    ],
                    tools=None,
                    model=router_model,
                    temperature=0.0,
                    max_tokens=200,
                ),
                timeout=15.0,
            )
            content = getattr(getattr(response, "message", None), "content", "") or ""
            parsed = _extract_json(content)
            if parsed:
                name = str(parsed.get("worker", "")).strip().lower()
                try:
                    confidence = float(parsed.get("confidence", 0.0))
                except (TypeError, ValueError):
                    confidence = 0.0
                reason = str(parsed.get("reason", "")).strip()[:160]
                if name in WORKERS and confidence >= 0.6:
                    return WorkerChoice(
                        name, "router", confidence, reason or f"router picked {name}"
                    )
                if name == "general" and confidence >= 0.4:
                    return WorkerChoice(
                        "general", "router", confidence, reason or "router picked general"
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    fallback = heuristic_worker(message)
    if fallback.confidence >= 0.6:
        return fallback
    return WorkerChoice(
        "general",
        "default",
        fallback.confidence,
        fallback.reason or "default worker",
    )

"""Model pricing, a per-day cost ledger, and run/ day budget guards.

Prices are never guessed: set MODEL_PRICES_JSON (USD per 1M tokens) to price
models, e.g. {"deepseek.v3.1": {"input": 0.27, "output": 1.10}}. Unknown
models are tracked in tokens but cost 0.0. Budgets of 0 mean "unlimited".
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from app.config import AppSettings, get_settings

logger = logging.getLogger(__name__)

Price = Tuple[float, float]  # (input USD per 1M tokens, output USD per 1M tokens)


def load_prices(settings: Optional[AppSettings] = None) -> Dict[str, Price]:
    """Parse MODEL_PRICES_JSON into {model_lower: (input, output)}."""
    settings = settings or get_settings()
    raw = settings.model_prices_json.strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("ignoring invalid MODEL_PRICES_JSON: %s", exc)
        return {}
    prices: Dict[str, Price] = {}
    for model, values in (payload or {}).items():
        if not isinstance(values, Mapping):
            continue
        try:
            prices[str(model).strip().lower()] = (
                float(values.get("input", 0.0)),
                float(values.get("output", 0.0)),
            )
        except (TypeError, ValueError):
            logger.warning("ignoring malformed price for model %s", model)
    return prices


def price_for(model: Optional[str], prices: Optional[Dict[str, Price]] = None) -> Price:
    """Exact match first, then the longest configured prefix of the model id."""
    prices = load_prices() if prices is None else prices
    name = (model or "").strip().lower()
    if name in prices:
        return prices[name]
    matches = [key for key in prices if key and name.startswith(key)]
    if matches:
        return prices[max(matches, key=len)]
    return (0.0, 0.0)


def estimate_cost(
    model: Optional[str],
    prompt_tokens: int,
    completion_tokens: int,
    prices: Optional[Dict[str, Price]] = None,
) -> float:
    """USD cost for one call; 0.0 when the model has no configured price."""
    input_price, output_price = price_for(model, prices)
    return round(
        (max(0, prompt_tokens) * input_price + max(0, completion_tokens) * output_price)
        / 1_000_000.0,
        8,
    )


@dataclass
class BudgetDecision:
    allowed: bool
    reason: str = ""
    totals: Dict[str, float] = field(default_factory=dict)


class RunBudget:
    """Tracks one agent run and reports when it must stop."""

    def __init__(
        self,
        model: Optional[str] = None,
        max_tokens: int = 0,
        max_cost_usd: float = 0.0,
        prices: Optional[Dict[str, Price]] = None,
    ) -> None:
        self.model = model
        self.max_tokens = max(0, int(max_tokens or 0))
        self.max_cost_usd = max(0.0, float(max_cost_usd or 0.0))
        self.prices = load_prices() if prices is None else prices
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.cost_usd = 0.0
        self.exceeded_reason = ""

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def charge(self, prompt_tokens: int, completion_tokens: int) -> bool:
        """Add usage and return False once a run budget is crossed."""
        prompt_tokens = max(0, int(prompt_tokens or 0))
        completion_tokens = max(0, int(completion_tokens or 0))
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.cost_usd += estimate_cost(
            self.model, prompt_tokens, completion_tokens, self.prices
        )
        if self.max_tokens and self.total_tokens > self.max_tokens:
            self.exceeded_reason = (
                f"run token budget exceeded ({self.total_tokens} > {self.max_tokens})"
            )
            return False
        if self.max_cost_usd and self.cost_usd > self.max_cost_usd:
            self.exceeded_reason = (
                f"run cost budget exceeded (${self.cost_usd:.4f} > ${self.max_cost_usd:.4f})"
            )
            return False
        return True

    @property
    def message(self) -> str:
        return (
            "หยุดเพราะเกินงบของ run นี้ "
            f"({self.exceeded_reason or 'budget exceeded'}). "
            "เพิ่ม MAX_RUN_TOKENS / MAX_RUN_COST_USD หรือลดขอบเขตงานแล้วลองใหม่."
        )


class CostLedger:
    """Stores one row per finished run in the traces SQLite database."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        settings = get_settings()
        self.db_path = Path(db_path) if db_path else settings.traces_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=10.0)
        connection.row_factory = sqlite3.Row
        return connection

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS costs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT UNIQUE,
                    session_id TEXT,
                    model TEXT,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0,
                    day TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def record(
        self,
        *,
        trace_id: Optional[str],
        session_id: Optional[str],
        model: Optional[str],
        usage: Mapping[str, Any],
        cost_usd: float,
    ) -> None:
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(usage.get("completion_tokens", 0) or 0)
        total_tokens = int(
            usage.get("total_tokens", prompt_tokens + completion_tokens) or 0
        )
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO costs (
                    trace_id, session_id, model, prompt_tokens, completion_tokens,
                    total_tokens, cost_usd, day, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    session_id,
                    model,
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    float(cost_usd or 0.0),
                    now.date().isoformat(),
                    now.isoformat(),
                ),
            )

    def day_totals(self, day: Optional[str] = None) -> Dict[str, Any]:
        day = day or datetime.now(timezone.utc).date().isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS runs,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens,
                       COALESCE(SUM(cost_usd), 0) AS cost_usd
                FROM costs WHERE day = ?
                """,
                (day,),
            ).fetchone()
        return {
            "day": day,
            "runs": int(row["runs"]),
            "prompt_tokens": int(row["prompt_tokens"]),
            "completion_tokens": int(row["completion_tokens"]),
            "total_tokens": int(row["total_tokens"]),
            "cost_usd": round(float(row["cost_usd"]), 8),
        }

    def recent(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT trace_id, session_id, model, prompt_tokens, completion_tokens,
                       total_tokens, cost_usd, day, created_at
                FROM costs ORDER BY id DESC LIMIT ?
                """,
                (max(1, min(200, int(limit))),),
            ).fetchall()
        return [dict(row) for row in rows]

    def summary(self, days: int = 14) -> Dict[str, Any]:
        """Aggregate usage metrics over the trailing N UTC days."""
        span = max(1, min(90, int(days or 14)))
        today = datetime.now(timezone.utc).date()
        start_day = (today - timedelta(days=span - 1)).isoformat()
        with self._connect() as conn:
            totals_row = conn.execute(
                """
                SELECT COUNT(*) AS runs,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens,
                       COALESCE(SUM(cost_usd), 0) AS cost_usd
                FROM costs WHERE day >= ?
                """,
                (start_day,),
            ).fetchone()
            daily_rows = conn.execute(
                """
                SELECT day,
                       COUNT(*) AS runs,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens,
                       COALESCE(SUM(cost_usd), 0) AS cost_usd
                FROM costs WHERE day >= ?
                GROUP BY day ORDER BY day ASC
                """,
                (start_day,),
            ).fetchall()
            model_rows = conn.execute(
                """
                SELECT COALESCE(NULLIF(model, ''), 'unknown') AS model,
                       COUNT(*) AS runs,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens,
                       COALESCE(SUM(cost_usd), 0) AS cost_usd
                FROM costs WHERE day >= ?
                GROUP BY COALESCE(NULLIF(model, ''), 'unknown')
                ORDER BY total_tokens DESC, runs DESC
                """,
                (start_day,),
            ).fetchall()

        by_day = {row["day"]: dict(row) for row in daily_rows}
        daily: List[Dict[str, Any]] = []
        for offset in range(span):
            day_str = (today - timedelta(days=span - 1 - offset)).isoformat()
            item = by_day.get(day_str)
            if item:
                daily.append(
                    {
                        "day": day_str,
                        "runs": int(item["runs"]),
                        "prompt_tokens": int(item["prompt_tokens"]),
                        "completion_tokens": int(item["completion_tokens"]),
                        "total_tokens": int(item["total_tokens"]),
                        "cost_usd": round(float(item["cost_usd"]), 8),
                    }
                )
            else:
                daily.append(
                    {
                        "day": day_str,
                        "runs": 0,
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                        "cost_usd": 0.0,
                    }
                )

        runs = int(totals_row["runs"])
        total_tokens = int(totals_row["total_tokens"])
        by_model = [
            {
                "model": row["model"],
                "runs": int(row["runs"]),
                "prompt_tokens": int(row["prompt_tokens"]),
                "completion_tokens": int(row["completion_tokens"]),
                "total_tokens": int(row["total_tokens"]),
                "cost_usd": round(float(row["cost_usd"]), 8),
            }
            for row in model_rows
        ]
        return {
            "summary": {
                "days": span,
                "start_day": start_day,
                "end_day": today.isoformat(),
                "runs": runs,
                "prompt_tokens": int(totals_row["prompt_tokens"]),
                "completion_tokens": int(totals_row["completion_tokens"]),
                "total_tokens": total_tokens,
                "cost_usd": round(float(totals_row["cost_usd"]), 8),
                "avg_tokens_per_run": round(total_tokens / runs, 1) if runs else 0.0,
            },
            "daily": daily,
            "by_model": by_model,
        }


def check_day_budget(
    ledger: CostLedger, settings: Optional[AppSettings] = None
) -> BudgetDecision:
    """Deny a new run when today's caps are already spent."""
    settings = settings or get_settings()
    totals = ledger.day_totals()
    if settings.max_day_tokens and totals["total_tokens"] >= settings.max_day_tokens:
        return BudgetDecision(
            allowed=False,
            reason=(
                f"daily token budget reached ({totals['total_tokens']} >= "
                f"{settings.max_day_tokens}); raise MAX_DAY_TOKENS or wait for tomorrow"
            ),
            totals=totals,
        )
    if settings.max_day_cost_usd and totals["cost_usd"] >= settings.max_day_cost_usd:
        return BudgetDecision(
            allowed=False,
            reason=(
                f"daily cost budget reached (${totals['cost_usd']:.4f} >= "
                f"${settings.max_day_cost_usd:.4f}); raise MAX_DAY_COST_USD or wait"
            ),
            totals=totals,
        )
    return BudgetDecision(allowed=True, totals=totals)


def build_run_budget(settings: Optional[AppSettings] = None) -> RunBudget:
    settings = settings or get_settings()
    return RunBudget(
        model=settings.model_name,
        max_tokens=settings.max_run_tokens,
        max_cost_usd=settings.max_run_cost_usd,
    )

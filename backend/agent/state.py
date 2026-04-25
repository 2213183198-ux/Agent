from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID


@dataclass
class AgentState:
    question: str
    session_id: UUID
    trace_id: UUID
    effective_question: str | None = None
    prior_question: str | None = None
    prior_final_sql: str | None = None
    followup_details: dict[str, Any] = field(default_factory=dict)
    reject_reason: str | None = None
    selected_tables: list[str] = field(default_factory=list)
    generated_sql: str | None = None
    sql_result: list[dict[str, Any]] = field(default_factory=list)
    python_code: str | None = None
    chart_json: dict[str, Any] | None = None
    chart_type: str | None = None
    report_md: str | None = None
    status: str = "running"
    error: str | None = None
    retries: int = 0
    sql_attempts: int = 0
    llm_tokens: int = 0
    steps: list[dict[str, Any]] = field(default_factory=list)

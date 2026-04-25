from __future__ import annotations

import asyncio
from uuid import uuid4

from agent.nodes import _build_followup_sql, _parse_followup_request, resolve_followup_node
from agent.state import AgentState


class _FakeMappingResult:
    def __init__(self, row: dict | None) -> None:
        self._row = row

    def mappings(self) -> "_FakeMappingResult":
        return self

    def first(self) -> dict | None:
        return self._row


class _FakeDb:
    def __init__(self, row: dict | None) -> None:
        self._row = row

    async def execute(self, stmt, params=None):  # noqa: ANN001
        return _FakeMappingResult(self._row)


def test_parse_followup_request_detects_time_window_override() -> None:
    details = _parse_followup_request("改成最近30天")
    assert details == {"time_window": {"count": 30, "unit": "day"}}


def test_build_followup_sql_supports_refund_rate_breakdown() -> None:
    sql = _build_followup_sql(
        {
            "metric": "refund_rate",
            "breakdown": "province",
            "base_time_window": {"count": 8, "unit": "week"},
        }
    )
    assert sql is not None
    assert "AS province" in sql
    assert "refund_rate" in sql


def test_resolve_followup_node_uses_previous_successful_question() -> None:
    state = AgentState(question="改成最近30天", session_id=uuid4(), trace_id=uuid4())
    db = _FakeDb(
        {
            "question": "What is the refund rate trend over the last 8 weeks?",
            "final_sql": "SELECT 1",
            "result_json": [],
            "chart_json": None,
        }
    )

    resolved = asyncio.run(resolve_followup_node(state, db))

    assert resolved.prior_question == "What is the refund rate trend over the last 8 weeks?"
    assert resolved.followup_details["metric"] == "refund_rate"
    assert resolved.followup_details["time_window"] == {"count": 30, "unit": "day"}
    assert resolved.effective_question is not None

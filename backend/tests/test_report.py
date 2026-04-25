from __future__ import annotations

import asyncio
from uuid import uuid4

from agent.nodes import (
    _clean_report_text,
    _report_has_low_quality_signals,
    _select_report_metric_columns,
    generate_report_node,
)
from agent.state import AgentState


def test_clean_report_text_collapses_repeated_words() -> None:
    report = "# Title\n\nThis report report analyzes the value value value by channel channel."

    cleaned = _clean_report_text(report)

    assert "report report" not in cleaned
    assert "value value" not in cleaned
    assert "channel channel" not in cleaned


def test_report_quality_flags_generic_filler() -> None:
    report = "# Title\n\nThis report analyzes GMV by channel.\n\nThe main number is 8."

    cleaned = _clean_report_text(report)

    assert _report_has_low_quality_signals(cleaned) is True


def test_select_report_metric_columns_prefers_gmv_when_gmv_and_aov_coexist() -> None:
    rows = [{"channel": "paid_ad", "gmv": 1000.0, "avg_order_value": 88.0}]

    metrics = _select_report_metric_columns(rows, "Compare GMV and average order value by user channel")

    assert metrics == ["gmv", "avg_order_value"]


def test_generate_report_node_falls_back_to_heuristic_report(monkeypatch) -> None:
    async def fake_try_llm_report(state):  # noqa: ANN001
        return None, 12

    monkeypatch.setattr("agent.nodes._try_llm_report", fake_try_llm_report)

    state = AgentState(
        question="Compare GMV and average order value by user channel",
        session_id=uuid4(),
        trace_id=uuid4(),
        selected_tables=["orders", "users"],
        generated_sql="SELECT channel, gmv, avg_order_value FROM demo",
        sql_result=[
            {"channel": "organic", "gmv": 1200.0, "avg_order_value": 80.0},
            {"channel": "paid_ad", "gmv": 950.0, "avg_order_value": 76.5},
        ],
        chart_type="bar",
        chart_json={"data": [], "layout": {}},
        status="running",
    )

    resolved = asyncio.run(generate_report_node(state))

    assert resolved.status == "success"
    assert resolved.report_md is not None
    assert resolved.report_md.startswith("# ")
    assert "GMV" in resolved.report_md
    assert "Rows returned" in resolved.report_md

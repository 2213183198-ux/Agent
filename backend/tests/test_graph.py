from __future__ import annotations

import asyncio
from uuid import uuid4

import agent.graph as graph_module


class _FakeDb:
    pass


def test_graph_retries_sql_until_success(monkeypatch) -> None:
    calls = {"execute_sql": 0, "fix_sql": 0}

    async def fake_resolve_followup_node(state, db):  # noqa: ANN001
        return state

    async def fake_select_schema_node(state):  # noqa: ANN001
        state.selected_tables = ["orders"]
        return state

    async def fake_nl2sql_node(state):  # noqa: ANN001
        state.generated_sql = "SELECT 1"
        return state

    async def fake_execute_sql_node(state, db):  # noqa: ANN001
        calls["execute_sql"] += 1
        if calls["execute_sql"] < 3:
            state.status = "error"
            state.error = f"boom-{calls['execute_sql']}"
        else:
            state.status = "running"
            state.error = None
            state.sql_result = [{"gmv": 100.0}]
        return state

    async def fake_fix_sql_node(state, max_retries=3):  # noqa: ANN001
        calls["fix_sql"] += 1
        state.retries += 1
        state.status = "running"
        state.error = None
        return state

    async def fake_execute_python_node(state, image):  # noqa: ANN001
        return state

    async def fake_generate_report_node(state):  # noqa: ANN001
        state.report_md = "ok"
        state.status = "success" if not state.error else "error"
        return state

    monkeypatch.setattr(graph_module, "resolve_followup_node", fake_resolve_followup_node)
    monkeypatch.setattr(graph_module, "select_schema_node", fake_select_schema_node)
    monkeypatch.setattr(graph_module, "nl2sql_node", fake_nl2sql_node)
    monkeypatch.setattr(graph_module, "execute_sql_node", fake_execute_sql_node)
    monkeypatch.setattr(graph_module, "fix_sql_node", fake_fix_sql_node)
    monkeypatch.setattr(graph_module, "execute_python_node", fake_execute_python_node)
    monkeypatch.setattr(graph_module, "generate_report_node", fake_generate_report_node)

    result = asyncio.run(
        graph_module.run_agent_graph(
            db=_FakeDb(),
            session_id=uuid4(),
            trace_id=uuid4(),
            question="weekly gmv trend",
        )
    )

    assert calls["execute_sql"] == 3
    assert calls["fix_sql"] == 2
    assert result["state"]["status"] == "success"

from __future__ import annotations

import asyncio
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

import routers.query as query_module
from db.session import get_db_session
from main import app


class _FakeScalarResult:
    def __init__(self, value=None) -> None:  # noqa: ANN001
        self._value = value

    def scalar_one(self):  # noqa: ANN201
        return self._value

    def scalar_one_or_none(self):  # noqa: ANN201
        return self._value


class _FakeDb:
    def __init__(self) -> None:
        self.session_id = uuid4()
        self.message_id = uuid4()
        self.trace_id = uuid4()
        self.calls: list[str] = []

    async def execute(self, stmt, params=None):  # noqa: ANN001
        sql = str(stmt)
        self.calls.append(sql)
        if "INSERT INTO system.sessions" in sql:
            return _FakeScalarResult(self.session_id)
        if "SELECT 1 FROM system.sessions" in sql:
            return _FakeScalarResult(1)
        if "INSERT INTO system.messages" in sql and "RETURNING message_id" in sql:
            return _FakeScalarResult(self.message_id)
        if "INSERT INTO trace.trace_records" in sql:
            return _FakeScalarResult(self.trace_id)
        return _FakeScalarResult(None)

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def test_analyze_endpoint_returns_result(monkeypatch) -> None:
    fake_db = _FakeDb()

    async def override_get_db_session():  # noqa: ANN202
        yield fake_db

    async def fake_run_agent_graph(db, session_id, trace_id, question):  # noqa: ANN001
        return {
            "duration_ms": 123,
            "state": {
                "question": question,
                "effective_question": None,
                "prior_question": None,
                "prior_final_sql": None,
                "followup_details": {},
                "reject_reason": None,
                "selected_tables": ["users", "orders"],
                "generated_sql": "SELECT 1",
                "sql_result": [{"channel": "organic", "gmv": 100.0, "avg_order_value": 50.0}],
                "python_code": None,
                "chart_json": {"data": [], "layout": {}},
                "chart_type": "bar",
                "report_md": "## Analysis Result",
                "status": "success",
                "error": None,
                "retries": 0,
                "sql_attempts": 1,
                "llm_tokens": 42,
                "steps": [{"step": 1, "tool": "nl2sql", "duration_ms": 10}],
                "session_id": session_id,
                "trace_id": trace_id,
            },
        }

    monkeypatch.setattr(query_module, "run_agent_graph", fake_run_agent_graph)
    app.dependency_overrides[get_db_session] = override_get_db_session

    async def run_request():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.post(
                "/api/v1/analyze",
                json={"question": "Compare GMV and average order value by user channel"},
            )

    try:
        response = asyncio.run(run_request())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "success"
    assert payload["session_id"] == str(fake_db.session_id)
    assert payload["trace_id"] == str(fake_db.trace_id)
    assert payload["result_preview"][0]["channel"] == "organic"

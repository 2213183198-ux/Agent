from __future__ import annotations

import time
from dataclasses import asdict
from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from agent.nodes import (
    execute_python_node,
    execute_sql_node,
    fix_sql_node,
    generate_report_node,
    nl2sql_node,
    resolve_followup_node,
    select_schema_node,
)
from agent.state import AgentState
from config import get_settings


MAX_SQL_FIX_RETRIES = 3


class WorkflowState(TypedDict):
    agent_state: AgentState


def _build_compiled_graph(
    db: AsyncSession,
    sandbox_image: str,
):
    graph = StateGraph(WorkflowState)

    async def resolve_followup_step(state: WorkflowState) -> dict[str, AgentState]:
        next_state = await resolve_followup_node(state["agent_state"], db)
        return {"agent_state": next_state}

    async def select_schema_step(state: WorkflowState) -> dict[str, AgentState]:
        next_state = await select_schema_node(state["agent_state"])
        return {"agent_state": next_state}

    async def nl2sql_step(state: WorkflowState) -> dict[str, AgentState]:
        next_state = await nl2sql_node(state["agent_state"])
        return {"agent_state": next_state}

    async def execute_sql_step(state: WorkflowState) -> dict[str, AgentState]:
        next_state = await execute_sql_node(state["agent_state"], db)
        return {"agent_state": next_state}

    async def fix_sql_step(state: WorkflowState) -> dict[str, AgentState]:
        next_state = await fix_sql_node(state["agent_state"], max_retries=MAX_SQL_FIX_RETRIES)
        return {"agent_state": next_state}

    async def execute_python_step(state: WorkflowState) -> dict[str, AgentState]:
        next_state = await execute_python_node(state["agent_state"], sandbox_image)
        return {"agent_state": next_state}

    async def generate_report_step(state: WorkflowState) -> dict[str, AgentState]:
        next_state = await generate_report_node(state["agent_state"])
        return {"agent_state": next_state}

    def route_after_schema_selection(state: WorkflowState) -> str:
        return "generate_report" if state["agent_state"].status == "rejected" else "nl2sql"

    def route_after_execute_sql(state: WorkflowState) -> str:
        agent_state = state["agent_state"]
        if agent_state.status == "error":
            if agent_state.retries < MAX_SQL_FIX_RETRIES:
                return "fix_sql"
            return "execute_python"
        return "execute_python"

    def route_after_fix_sql(state: WorkflowState) -> str:
        agent_state = state["agent_state"]
        if agent_state.status == "error" or agent_state.error:
            return "execute_python"
        return "execute_sql"

    graph.add_node("resolve_followup", resolve_followup_step)
    graph.add_node("select_schema", select_schema_step)
    graph.add_node("nl2sql", nl2sql_step)
    graph.add_node("execute_sql", execute_sql_step)
    graph.add_node("fix_sql", fix_sql_step)
    graph.add_node("execute_python", execute_python_step)
    graph.add_node("generate_report", generate_report_step)

    graph.add_edge(START, "resolve_followup")
    graph.add_edge("resolve_followup", "select_schema")
    graph.add_conditional_edges(
        "select_schema",
        route_after_schema_selection,
        {
            "nl2sql": "nl2sql",
            "generate_report": "generate_report",
        },
    )
    graph.add_edge("nl2sql", "execute_sql")
    graph.add_conditional_edges(
        "execute_sql",
        route_after_execute_sql,
        {
            "fix_sql": "fix_sql",
            "execute_python": "execute_python",
        },
    )
    graph.add_conditional_edges(
        "fix_sql",
        route_after_fix_sql,
        {
            "execute_sql": "execute_sql",
            "execute_python": "execute_python",
        },
    )
    graph.add_edge("execute_python", "generate_report")
    graph.add_edge("generate_report", END)

    return graph.compile()


async def run_agent_graph(
    db: AsyncSession,
    session_id: UUID,
    trace_id: UUID,
    question: str,
) -> dict[str, Any]:
    settings = get_settings()
    state = AgentState(question=question, session_id=session_id, trace_id=trace_id)
    started = time.monotonic()
    compiled_graph = _build_compiled_graph(db, settings.sandbox_image)
    result = await compiled_graph.ainvoke({"agent_state": state})
    final_state = result["agent_state"]

    return {
        "state": asdict(final_state),
        "duration_ms": int((time.monotonic() - started) * 1000),
    }

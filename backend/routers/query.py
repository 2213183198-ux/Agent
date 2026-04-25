import json
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agent.graph import run_agent_graph
from db.session import get_db_session


router = APIRouter(prefix="/api/v1", tags=["analyze"])


class AnalyzeRequest(BaseModel):
    session_id: UUID | None = None
    question: str = Field(min_length=1, max_length=4000)


class AnalyzeResponse(BaseModel):
    trace_id: UUID
    session_id: UUID
    status: str
    report: str | None
    sql: str | None
    chart: dict | None
    chart_type: str | None
    result_preview: list[dict] = Field(default_factory=list)
    trace: dict


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze(
    payload: AnalyzeRequest,
    db: AsyncSession = Depends(get_db_session),
) -> AnalyzeResponse:
    session_id = payload.session_id

    if session_id is None:
        session_result = await db.execute(
            text(
                """
                INSERT INTO system.sessions (title)
                VALUES (:title)
                RETURNING session_id
                """
            ),
            {"title": payload.question[:80]},
        )
        session_id = session_result.scalar_one()
    else:
        existing = await db.execute(
            text("SELECT 1 FROM system.sessions WHERE session_id = :session_id"),
            {"session_id": session_id},
        )
        if existing.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Session not found")

    message_result = await db.execute(
        text(
            """
            INSERT INTO system.messages (session_id, role, content)
            VALUES (:session_id, 'user', :content)
            RETURNING message_id
            """
        ),
        {"session_id": session_id, "content": payload.question},
    )
    message_id = message_result.scalar_one()

    trace_result = await db.execute(
        text(
            """
            INSERT INTO trace.trace_records (
                session_id,
                message_id,
                steps,
                status,
                created_at
            )
            VALUES (
                :session_id,
                :message_id,
                CAST(:steps AS jsonb),
                'running',
                :created_at
            )
            RETURNING trace_id
            """
        ),
        {
            "session_id": session_id,
            "message_id": message_id,
            "steps": "[]",
            "created_at": datetime.now(UTC),
        },
    )
    trace_id = trace_result.scalar_one()

    await db.execute(
        text(
            """
            UPDATE system.messages
            SET trace_id = :trace_id
            WHERE message_id = :message_id
            """
        ),
        {"trace_id": trace_id, "message_id": message_id},
    )
    await db.execute(
        text(
            """
            UPDATE system.sessions
            SET updated_at = :updated_at
            WHERE session_id = :session_id
            """
        ),
        {"updated_at": datetime.now(UTC), "session_id": session_id},
    )
    await db.commit()

    try:
        agent_result = await run_agent_graph(
            db=db,
            session_id=session_id,
            trace_id=trace_id,
            question=payload.question,
        )
        state = agent_result["state"]
    except Exception as exc:
        error_message = str(exc)
        await db.rollback()
        await db.execute(
            text(
                """
                UPDATE trace.trace_records
                SET
                    status = 'error',
                    error_msg = :error_msg,
                    finished_at = :finished_at
                WHERE trace_id = :trace_id
                """
            ),
            {
                "error_msg": error_message,
                "finished_at": datetime.now(UTC),
                "trace_id": trace_id,
            },
        )
        await db.execute(
            text(
                """
                INSERT INTO system.messages (session_id, role, content, trace_id)
                VALUES (:session_id, 'assistant', :content, :trace_id)
                """
            ),
            {
                "session_id": session_id,
                "content": f"Analysis failed: {error_message}",
                "trace_id": trace_id,
            },
        )
        await db.commit()
        raise HTTPException(status_code=500, detail=f"Agent execution failed: {error_message}") from exc

    await db.rollback()
    await db.execute(
        text(
            """
            UPDATE trace.trace_records
            SET
                steps = CAST(:steps AS jsonb),
                final_sql = :final_sql,
                result_json = CAST(:result_json AS jsonb),
                chart_json = CAST(:chart_json AS jsonb),
                report_md = :report_md,
                llm_tokens = :llm_tokens,
                duration_ms = :duration_ms,
                status = :status,
                error_msg = :error_msg,
                finished_at = :finished_at
            WHERE trace_id = :trace_id
            """
        ),
        {
            "steps": json.dumps(state["steps"], ensure_ascii=False),
            "final_sql": state["generated_sql"],
            "result_json": json.dumps(state["sql_result"], ensure_ascii=False),
            "chart_json": json.dumps(state["chart_json"], ensure_ascii=False)
            if state["chart_json"] is not None
            else None,
            "report_md": state["report_md"],
            "llm_tokens": state["llm_tokens"],
            "duration_ms": agent_result["duration_ms"],
            "status": state["status"],
            "error_msg": state["error"],
            "finished_at": datetime.now(UTC),
            "trace_id": trace_id,
        },
    )
    assistant_content = state["report_md"] or state["error"] or "No report generated."
    await db.execute(
        text(
            """
            INSERT INTO system.messages (session_id, role, content, trace_id)
            VALUES (:session_id, 'assistant', :content, :trace_id)
            """
        ),
        {
            "session_id": session_id,
            "content": assistant_content,
            "trace_id": trace_id,
        },
    )
    await db.execute(
        text(
            """
            UPDATE system.sessions
            SET updated_at = :updated_at
            WHERE session_id = :session_id
            """
        ),
        {"updated_at": datetime.now(UTC), "session_id": session_id},
    )
    await db.commit()

    return AnalyzeResponse(
        trace_id=trace_id,
        session_id=session_id,
        status=state["status"],
        report=state["report_md"],
        sql=state["generated_sql"],
        chart=state["chart_json"],
        chart_type=state["chart_type"],
        result_preview=state["sql_result"][:5],
        trace={
            "steps": state["steps"],
            "duration_ms": agent_result["duration_ms"],
            "status": state["status"],
            "error": state["error"],
        },
    )

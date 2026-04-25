from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_db_session


router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


class SessionCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class SessionItem(BaseModel):
    session_id: UUID
    title: str | None
    created_at: str
    updated_at: str
    message_count: int = 0


class MessageItem(BaseModel):
    message_id: UUID
    session_id: UUID
    role: str
    content: str
    trace_id: UUID | None
    created_at: str


class SessionDetailResponse(BaseModel):
    session: SessionItem
    messages: list[MessageItem]


class TraceDetailResponse(BaseModel):
    trace_id: UUID
    session_id: UUID
    message_id: UUID | None
    steps: list[dict[str, Any]]
    final_sql: str | None
    result_json: list[dict[str, Any]] | None
    chart_json: dict[str, Any] | None
    report_md: str | None
    llm_tokens: int | None
    duration_ms: int | None
    status: str
    error_msg: str | None
    created_at: str
    finished_at: str | None


@router.post("", response_model=SessionItem, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: SessionCreateRequest,
    db: AsyncSession = Depends(get_db_session),
) -> SessionItem:
    result = await db.execute(
        text(
            """
            INSERT INTO system.sessions (title)
            VALUES (:title)
            RETURNING session_id, title, created_at, updated_at
            """
        ),
        {"title": payload.title},
    )
    await db.commit()
    row = result.mappings().one()
    return SessionItem(
        session_id=row["session_id"],
        title=row["title"],
        created_at=row["created_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
        message_count=0,
    )


@router.get("", response_model=list[SessionItem])
async def list_sessions(db: AsyncSession = Depends(get_db_session)) -> list[SessionItem]:
    result = await db.execute(
        text(
            """
            SELECT
                s.session_id,
                s.title,
                s.created_at,
                s.updated_at,
                COUNT(m.message_id) AS message_count
            FROM system.sessions AS s
            LEFT JOIN system.messages AS m ON m.session_id = s.session_id
            GROUP BY s.session_id
            ORDER BY s.updated_at DESC, s.created_at DESC
            """
        )
    )
    sessions: list[SessionItem] = []
    for row in result.mappings():
        sessions.append(
            SessionItem(
                session_id=row["session_id"],
                title=row["title"],
                created_at=row["created_at"].isoformat(),
                updated_at=row["updated_at"].isoformat(),
                message_count=int(row["message_count"] or 0),
            )
        )
    return sessions


@router.get("/{session_id}", response_model=SessionDetailResponse)
async def get_session_detail(
    session_id: UUID,
    db: AsyncSession = Depends(get_db_session),
) -> SessionDetailResponse:
    session_row = await db.execute(
        text(
            """
            SELECT
                s.session_id,
                s.title,
                s.created_at,
                s.updated_at,
                COUNT(m.message_id) AS message_count
            FROM system.sessions AS s
            LEFT JOIN system.messages AS m ON m.session_id = s.session_id
            WHERE s.session_id = :session_id
            GROUP BY s.session_id
            """
        ),
        {"session_id": session_id},
    )
    session_data = session_row.mappings().first()
    if session_data is None:
        raise HTTPException(status_code=404, detail="Session not found")

    message_rows = await db.execute(
        text(
            """
            SELECT message_id, session_id, role, content, trace_id, created_at
            FROM system.messages
            WHERE session_id = :session_id
            ORDER BY created_at ASC
            """
        ),
        {"session_id": session_id},
    )

    messages = [
        MessageItem(
            message_id=row["message_id"],
            session_id=row["session_id"],
            role=row["role"],
            content=row["content"],
            trace_id=row["trace_id"],
            created_at=row["created_at"].isoformat(),
        )
        for row in message_rows.mappings()
    ]

    session = SessionItem(
        session_id=session_data["session_id"],
        title=session_data["title"],
        created_at=session_data["created_at"].isoformat(),
        updated_at=session_data["updated_at"].isoformat(),
        message_count=int(session_data["message_count"] or 0),
    )
    return SessionDetailResponse(session=session, messages=messages)


@router.get("/{session_id}/trace/{trace_id}", response_model=TraceDetailResponse)
async def get_trace_detail(
    session_id: UUID,
    trace_id: UUID,
    db: AsyncSession = Depends(get_db_session),
) -> TraceDetailResponse:
    trace_row = await db.execute(
        text(
            """
            SELECT
                trace_id,
                session_id,
                message_id,
                steps,
                final_sql,
                result_json,
                chart_json,
                report_md,
                llm_tokens,
                duration_ms,
                status,
                error_msg,
                created_at,
                finished_at
            FROM trace.trace_records
            WHERE session_id = :session_id
              AND trace_id = :trace_id
            """
        ),
        {"session_id": session_id, "trace_id": trace_id},
    )
    row = trace_row.mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Trace not found")

    return TraceDetailResponse(
        trace_id=row["trace_id"],
        session_id=row["session_id"],
        message_id=row["message_id"],
        steps=row["steps"] or [],
        final_sql=row["final_sql"],
        result_json=row["result_json"],
        chart_json=row["chart_json"],
        report_md=row["report_md"],
        llm_tokens=row["llm_tokens"],
        duration_ms=row["duration_ms"],
        status=row["status"],
        error_msg=row["error_msg"],
        created_at=row["created_at"].isoformat(),
        finished_at=row["finished_at"].isoformat() if row["finished_at"] else None,
    )

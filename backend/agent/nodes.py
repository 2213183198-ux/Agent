from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import time
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agent.prompts import (
    build_fix_sql_messages,
    build_nl2sql_messages,
    build_report_messages,
    build_schema_selection_messages,
)
from agent.state import AgentState
from config import get_settings
from llm.client import chat_completion
from metadata_loader import build_biz_schema_context, build_biz_table_catalog, get_biz_tables
from sandbox.executor import run_in_sandbox
from sandbox.validator import SQLValidationError, validate_sql

logger = logging.getLogger(__name__)

KEYWORD_TABLE_MAP: dict[str, list[str]] = {
    "退款": ["refunds", "orders"],
    "refund": ["refunds", "orders"],
    "gmv": ["orders"],
    "营收": ["orders"],
    "销售": ["orders", "order_items", "products"],
    "sales": ["orders", "order_items", "products"],
    "品类": ["order_items", "products", "categories", "orders"],
    "类目": ["order_items", "products", "categories", "orders"],
    "category": ["order_items", "products", "categories", "orders"],
    "categories": ["order_items", "products", "categories", "orders"],
    "商品": ["order_items", "products", "orders"],
    "product": ["order_items", "products", "orders"],
    "products": ["order_items", "products", "orders"],
    "活动": ["order_campaigns", "campaigns", "orders"],
    "campaign": ["order_campaigns", "campaigns", "orders"],
    "campaigns": ["order_campaigns", "campaigns", "orders"],
    "渠道": ["users", "orders"],
    "channel": ["users", "orders"],
    "channels": ["users", "orders"],
    "用户": ["users", "orders"],
    "客单价": ["orders"],
    "average order value": ["orders"],
    "aov": ["orders"],
    "复购": ["orders", "users"],
    "repurchase": ["orders", "users"],
    "城市": ["orders", "users"],
    "地区": ["orders", "users"],
    "省份": ["orders", "users"],
}

QUESTION_METRIC_HINTS: list[tuple[str, list[str]]] = [
    ("refund_rate", ["refund rate", "退款率"]),
    ("repurchase_rate", ["repurchase", "复购"]),
    ("avg_order_value", ["aov", "average order value", "客单价"]),
    ("sales_amount", ["sales", "销售", "销售额"]),
    ("gmv", ["gmv", "营收"]),
    ("refund_amount", ["refund amount", "退款金额"]),
    ("paid_orders", ["paid orders", "支付订单"]),
    ("order_count", ["orders", "订单"]),
    ("units_sold", ["units", "销量"]),
]

DIMENSION_PRIORITY = [
    "week_start",
    "month",
    "day",
    "period_label",
    "category_name",
    "campaign_name",
    "channel",
    "province",
    "city",
    "city_tier",
]

OUT_OF_SCOPE_PATTERNS: list[tuple[str, list[str], str, str]] = [
    (
        "traffic",
        ["uv", "pv", "traffic", "visitor", "visitors", "page view", "pageview", "session", "流量", "访客", "访问", "浏览"],
        "Traffic or visit events are not available in the current database.",
        "当前数据库不包含流量或访问事件数据。",
    ),
    (
        "ad_spend",
        ["roas", "roi", "ad spend", "marketing spend", "cac", "cpc", "广告费", "投放", "获客成本", "投资回报"],
        "Ad spend and marketing attribution data are not available in the current database.",
        "当前数据库不包含广告投放或营销归因数据。",
    ),
    (
        "supplier",
        ["supplier", "vendor", "供应商", "采购"],
        "Supplier and procurement data are not available in the current database.",
        "当前数据库不包含供应商或采购数据。",
    ),
    (
        "service_quality",
        ["nps", "csat", "satisfaction", "review score", "service quality", "满意度", "差评", "评价", "客服"],
        "Customer service quality and satisfaction data are not available in the current database.",
        "当前数据库不包含客服质量或满意度数据。",
    ),
    (
        "profit",
        ["profit", "gross margin", "net margin", "margin", "利润", "毛利", "利润率", "毛利率"],
        "Profit and margin metrics are not available because cost data is not modeled in the current database.",
        "当前数据库没有成本字段，因此无法计算利润或毛利指标。",
    ),
    (
        "employee",
        ["employee", "staff", "salary", "headcount", "员工", "薪资", "人力", "部门"],
        "Employee and HR data are not available in the current database.",
        "当前数据库不包含员工或人力数据。",
    ),
    (
        "weather",
        ["weather", "天气"],
        "Weather data is not available in the current database.",
        "当前数据库不包含天气数据。",
    ),
]

FOLLOWUP_CUES = [
    "按",
    "改成",
    "改为",
    "只看",
    "只保留",
    "继续",
    "上面的",
    "上一个",
    "上次",
    "那",
    "这个",
    "细分",
    "对比",
    "change to",
    "change it to",
    "split by",
    "break down by",
    "filter to",
    "only show",
    "compare with",
    "what about",
    "same metric",
]

CHANNEL_FILTER_MAP = {
    "organic": ["organic", "自然流量", "自然"],
    "paid_ad": ["paid_ad", "paid ad", "ad", "ads", "广告", "投放"],
    "referral": ["referral", "推荐", "老带新"],
}

TIME_WINDOW_PATTERN_ZH = re.compile(r"(?:最近|过去)\s*(\d+)\s*(天|周)")
TIME_WINDOW_PATTERN_EN = re.compile(r"(?:last|recent)\s*(\d+)\s*(day|days|week|weeks)", re.IGNORECASE)


def _analysis_question(state: AgentState) -> str:
    return state.effective_question or state.question


def _serialize_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _preview(value: Any) -> Any:
    if isinstance(value, list):
        return value[:3]
    if isinstance(value, dict):
        return {key: value[key] for key in list(value)[:5]}
    if isinstance(value, str):
        return value[:240]
    return value


def _record_step(state: AgentState, step: str, started: float, output: Any) -> None:
    state.steps.append(
        {
            "step": len(state.steps) + 1,
            "tool": step,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "output_preview": _preview(output),
        }
    )


def _contains_any(question: str, words: Iterable[str]) -> bool:
    question_lc = question.lower()
    return any(word.lower() in question_lc for word in words)


def _contains_cjk(text_value: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text_value)


def _detect_reject_reason(question: str) -> str | None:
    question_lc = question.lower()
    use_zh = _contains_cjk(question)
    for _, keywords, reason_en, reason_zh in OUT_OF_SCOPE_PATTERNS:
        if any(keyword.lower() in question_lc for keyword in keywords):
            return reason_zh if use_zh else reason_en
    return None


def _infer_metric_from_question(question: str) -> str | None:
    q = question.lower()
    if "退款率" in question or "refund rate" in q:
        return "refund_rate"
    if "客单价" in question or "average order value" in q or "aov" in q:
        return "avg_order_value"
    if "复购" in question or "repurchase" in q:
        return "repurchase_rate"
    if "活动" in question or "campaign" in q:
        return "campaign_gmv"
    if "品类" in question or "类目" in question or "category" in q or "categories" in q:
        return "category_sales"
    if "渠道" in question or "channel" in q:
        return "channel_overview"
    if _contains_any(question, ["趋势", "变化", "走势", "trend", "weekly", "week"]) and _contains_any(
        question, ["gmv", "营收", "订单", "order"]
    ):
        return "orders_gmv_trend"
    if "gmv" in q or "营收" in question or "订单" in question or "order" in q:
        return "orders_gmv_trend"
    return None


def _infer_tables(question: str) -> list[str]:
    tables: list[str] = []
    for keyword, table_names in KEYWORD_TABLE_MAP.items():
        if keyword.lower() in question.lower():
            tables.extend(table_names)

    if not tables:
        tables = ["orders"]

    return _sanitize_table_names(tables)


def _should_prefer_rule_sql(question: str) -> bool:
    q = question.lower()
    return any(
        [
            "退款率" in question,
            "refund rate" in q,
            "渠道" in question,
            "channel" in q,
            "品类" in question,
            "类目" in question,
            "category" in q,
            "categories" in q,
            "活动" in question,
            "campaign" in q,
            "复购" in question,
            "repurchase" in q,
            "客单价" in question,
            "average order value" in q,
            "aov" in q,
            (
                _contains_any(question, ["趋势", "变化", "走势", "trend", "weekly", "week"])
                and _contains_any(question, ["gmv", "营收", "订单", "order"])
            ),
        ]
    )


def _sanitize_table_names(table_names: Iterable[str]) -> list[str]:
    biz_tables = get_biz_tables().keys()
    seen: set[str] = set()
    selected: list[str] = []

    for table_name in table_names:
        clean_name = table_name.split(".")[-1].strip()
        if clean_name in biz_tables and clean_name not in seen:
            selected.append(clean_name)
            seen.add(clean_name)

    return selected or ["orders"]


def _extract_time_window(question: str) -> dict[str, Any] | None:
    matched_zh = TIME_WINDOW_PATTERN_ZH.search(question)
    if matched_zh:
        count = int(matched_zh.group(1))
        unit = "day" if matched_zh.group(2) == "天" else "week"
        return {"count": count, "unit": unit}

    matched_en = TIME_WINDOW_PATTERN_EN.search(question)
    if matched_en:
        count = int(matched_en.group(1))
        unit_text = matched_en.group(2).lower()
        unit = "day" if unit_text.startswith("day") else "week"
        return {"count": count, "unit": unit}

    return None


def _extract_breakdown_dimension(question: str) -> str | None:
    q = question.lower()
    if _contains_any(question, ["按渠道", "渠道细分"]) or "split by channel" in q or "by channel" in q:
        return "channel"
    if _contains_any(question, ["按地区", "按省份", "按区域", "地区细分", "省份细分"]) or "by province" in q or "by region" in q:
        return "province"
    if _contains_any(question, ["按城市线级", "按城市等级", "城市线级细分"]) or "by city tier" in q:
        return "city_tier"
    if _contains_any(question, ["按品类", "按类目"]) or "by category" in q:
        return "category"
    if "by campaign" in q or "按活动" in question:
        return "campaign"
    return None


def _extract_channel_filter(question: str) -> str | None:
    q = question.lower()
    for value, aliases in CHANNEL_FILTER_MAP.items():
        if any(alias.lower() in q for alias in aliases):
            return value
    return None


def _extract_comparison(question: str) -> str | None:
    q = question.lower()
    if _contains_any(question, ["和上周比", "对比上周", "上周相比"]) or "vs last week" in q or "compare with last week" in q:
        return "last_week"
    if _contains_any(question, ["和上月比", "对比上月", "上月相比"]) or "vs last month" in q or "compare with last month" in q:
        return "last_month"
    return None


def _parse_followup_request(question: str) -> dict[str, Any] | None:
    details: dict[str, Any] = {}

    breakdown = _extract_breakdown_dimension(question)
    if breakdown:
        details["breakdown"] = breakdown

    time_window = _extract_time_window(question)
    if time_window:
        details["time_window"] = time_window

    channel_filter = _extract_channel_filter(question)
    if channel_filter and _contains_any(question, ["只看", "只保留", "only", "filter"]):
        details["channel_filter"] = channel_filter

    comparison = _extract_comparison(question)
    if comparison:
        details["comparison"] = comparison

    if not details:
        return None

    question_lc = question.lower()
    if any(cue.lower() in question_lc for cue in FOLLOWUP_CUES) or _infer_metric_from_question(question) is None:
        return details
    return None


def _compose_followup_question(
    previous_question: str,
    followup_question: str,
    details: dict[str, Any],
) -> str:
    parts = [f"Previous analysis question: {previous_question}", f"Follow-up instruction: {followup_question}"]

    metric = details.get("metric")
    if metric:
        parts.append(f"Carry over metric: {metric}.")

    if details.get("time_window"):
        time_window = details["time_window"]
        parts.append(f"Use time window: last {time_window['count']} {time_window['unit']}(s).")

    if details.get("breakdown"):
        parts.append(f"Break down by: {details['breakdown']}.")

    if details.get("channel_filter"):
        parts.append(f"Filter channel to: {details['channel_filter']}.")

    if details.get("comparison"):
        parts.append(f"Add comparison against: {details['comparison']}.")

    return "\n".join(parts)


async def _load_prior_context(
    db: AsyncSession,
    session_id: UUID,
    trace_id: UUID,
) -> dict[str, Any] | None:
    result = await db.execute(
        text(
            """
            SELECT
                t.final_sql,
                t.result_json,
                t.chart_json,
                m.content AS question
            FROM trace.trace_records AS t
            JOIN system.messages AS m ON m.message_id = t.message_id
            WHERE t.session_id = :session_id
              AND t.trace_id != :trace_id
              AND t.status = 'success'
            ORDER BY t.created_at DESC
            LIMIT 1
            """
        ),
        {"session_id": session_id, "trace_id": trace_id},
    )
    row = result.mappings().first()
    return dict(row) if row else None


def _time_window_or_default(
    followup_details: dict[str, Any],
    *,
    default_count: int,
    default_unit: str,
) -> dict[str, Any]:
    return (
        followup_details.get("time_window")
        or followup_details.get("base_time_window")
        or {"count": default_count, "unit": default_unit}
    )


def _time_condition(expr: str, time_window: dict[str, Any] | None) -> str:
    if not time_window:
        return ""
    unit = "days" if time_window["unit"] == "day" else "weeks"
    return f" AND {expr} >= NOW() - INTERVAL '{int(time_window['count'])} {unit}'"


def _time_bucket(expr: str, time_window: dict[str, Any] | None) -> str:
    if time_window and time_window["unit"] == "day":
        return f"date_trunc('day', {expr})"
    return f"date_trunc('week', {expr})"


def _result_limit(time_window: dict[str, Any] | None, default_limit: int) -> int:
    if not time_window:
        return default_limit
    return min(max(int(time_window["count"]), 2), 31 if time_window["unit"] == "day" else 12)


def _channel_join_and_filter(channel_filter: str | None, require_user_join: bool = False) -> tuple[str, str]:
    join_clause = "JOIN biz.users AS u ON u.user_id = o.user_id" if channel_filter or require_user_join else ""
    filter_clause = f" AND u.channel = '{channel_filter}'" if channel_filter else ""
    return join_clause, filter_clause


def _dimension_config(breakdown: str | None) -> dict[str, Any] | None:
    if breakdown == "channel":
        return {
            "label": "channel",
            "select": "u.channel AS channel",
            "group": "u.channel",
            "require_user_join": True,
        }
    if breakdown == "province":
        expr = "COALESCE(o.province, 'Unknown')"
        return {"label": "province", "select": f"{expr} AS province", "group": expr, "require_user_join": False}
    if breakdown == "city_tier":
        expr = "COALESCE(o.city_tier, 0)"
        return {"label": "city_tier", "select": f"{expr} AS city_tier", "group": expr, "require_user_join": False}
    return None


def _comparison_window_config(comparison: str, expr: str) -> dict[str, str] | None:
    if comparison == "last_week":
        current_start = "date_trunc('week', NOW()) - INTERVAL '1 week'"
        current_end = "date_trunc('week', NOW())"
        previous_start = "date_trunc('week', NOW()) - INTERVAL '2 weeks'"
        previous_end = "date_trunc('week', NOW()) - INTERVAL '1 week'"
    elif comparison == "last_month":
        current_start = "date_trunc('month', NOW()) - INTERVAL '1 month'"
        current_end = "date_trunc('month', NOW())"
        previous_start = "date_trunc('month', NOW()) - INTERVAL '2 months'"
        previous_end = "date_trunc('month', NOW()) - INTERVAL '1 month'"
    else:
        return None

    case_expr = f"""
CASE
    WHEN {expr} >= {current_start} AND {expr} < {current_end} THEN 'current_period'
    WHEN {expr} >= {previous_start} AND {expr} < {previous_end} THEN 'previous_period'
    ELSE NULL
END
""".strip()
    where_expr = f"{expr} >= {previous_start} AND {expr} < {current_end}"
    order_expr = "CASE period_label WHEN 'current_period' THEN 0 ELSE 1 END"
    return {"case_expr": case_expr, "where_expr": where_expr, "order_expr": order_expr}


def _build_refund_rate_trend_sql(
    *,
    time_window: dict[str, Any] | None,
    channel_filter: str | None = None,
) -> str:
    order_expr = "COALESCE(o.paid_at, o.created_at)"
    refund_expr = "COALESCE(r.completed_at, r.created_at)"
    order_bucket = _time_bucket(order_expr, time_window)
    refund_bucket = _time_bucket(refund_expr, time_window)
    limit = _result_limit(time_window, 8)
    user_join, channel_clause = _channel_join_and_filter(channel_filter)

    return f"""
WITH paid_orders AS (
    SELECT
        {order_bucket} AS week_start,
        SUM(COALESCE(o.paid_amount, 0)) AS paid_gmv
    FROM biz.orders AS o
    {user_join}
    WHERE o.order_status IN ('paid', 'shipped', 'completed')
    {_time_condition(order_expr, time_window)}
    {channel_clause}
    GROUP BY 1
),
refund_orders AS (
    SELECT
        {refund_bucket} AS week_start,
        SUM(r.amount) AS refund_amount
    FROM biz.refunds AS r
    JOIN biz.orders AS o ON o.order_id = r.order_id
    {user_join}
    WHERE r.refund_status IN ('approved', 'completed')
    {_time_condition(refund_expr, time_window)}
    {channel_clause}
    GROUP BY 1
)
SELECT
    p.week_start,
    p.paid_gmv,
    COALESCE(r.refund_amount, 0) AS refund_amount,
    CASE
        WHEN p.paid_gmv = 0 THEN 0
        ELSE ROUND(COALESCE(r.refund_amount, 0) / p.paid_gmv, 4)
    END AS refund_rate
FROM paid_orders AS p
LEFT JOIN refund_orders AS r ON r.week_start = p.week_start
ORDER BY p.week_start DESC
LIMIT {limit}
""".strip()


def _build_refund_rate_breakdown_sql(
    *,
    breakdown: str,
    time_window: dict[str, Any] | None,
    channel_filter: str | None = None,
) -> str | None:
    dimension = _dimension_config(breakdown)
    if dimension is None:
        return None

    user_join, channel_clause = _channel_join_and_filter(channel_filter, dimension["require_user_join"])
    time_condition = _time_condition("COALESCE(o.paid_at, o.created_at)", time_window)

    return f"""
SELECT
    {dimension['select']},
    ROUND(
        COALESCE(SUM(CASE WHEN r.refund_status IN ('approved', 'completed') THEN r.amount ELSE 0 END), 0)
        / NULLIF(SUM(CASE WHEN o.order_status IN ('paid', 'shipped', 'completed') THEN COALESCE(o.paid_amount, 0) ELSE 0 END), 0),
        4
    ) AS refund_rate,
    ROUND(COALESCE(SUM(CASE WHEN r.refund_status IN ('approved', 'completed') THEN r.amount ELSE 0 END), 0), 2) AS refund_amount,
    ROUND(SUM(CASE WHEN o.order_status IN ('paid', 'shipped', 'completed') THEN COALESCE(o.paid_amount, 0) ELSE 0 END), 2) AS paid_gmv
FROM biz.orders AS o
LEFT JOIN biz.refunds AS r ON r.order_id = o.order_id
{user_join}
WHERE 1 = 1
{time_condition}
{channel_clause}
GROUP BY {dimension['group']}
ORDER BY refund_rate DESC NULLS LAST
LIMIT 10
""".strip()


def _build_refund_rate_comparison_sql(
    *,
    comparison: str,
    channel_filter: str | None = None,
) -> str | None:
    paid_cfg = _comparison_window_config(comparison, "COALESCE(o.paid_at, o.created_at)")
    refund_cfg = _comparison_window_config(comparison, "COALESCE(r.completed_at, r.created_at)")
    if paid_cfg is None or refund_cfg is None:
        return None

    user_join, channel_clause = _channel_join_and_filter(channel_filter)

    return f"""
WITH paid_orders AS (
    SELECT
        {paid_cfg['case_expr']} AS period_label,
        SUM(COALESCE(o.paid_amount, 0)) AS paid_gmv
    FROM biz.orders AS o
    {user_join}
    WHERE o.order_status IN ('paid', 'shipped', 'completed')
      AND {paid_cfg['where_expr']}
      {channel_clause}
    GROUP BY 1
),
refund_orders AS (
    SELECT
        {refund_cfg['case_expr']} AS period_label,
        SUM(r.amount) AS refund_amount
    FROM biz.refunds AS r
    JOIN biz.orders AS o ON o.order_id = r.order_id
    {user_join}
    WHERE r.refund_status IN ('approved', 'completed')
      AND {refund_cfg['where_expr']}
      {channel_clause}
    GROUP BY 1
)
SELECT
    p.period_label,
    ROUND(COALESCE(r.refund_amount, 0), 2) AS refund_amount,
    ROUND(p.paid_gmv, 2) AS paid_gmv,
    CASE
        WHEN p.paid_gmv = 0 THEN 0
        ELSE ROUND(COALESCE(r.refund_amount, 0) / p.paid_gmv, 4)
    END AS refund_rate
FROM paid_orders AS p
LEFT JOIN refund_orders AS r ON r.period_label = p.period_label
WHERE p.period_label IS NOT NULL
ORDER BY {paid_cfg['order_expr']}
""".strip()


def _build_avg_order_value_trend_sql(
    *,
    time_window: dict[str, Any] | None,
    channel_filter: str | None = None,
) -> str:
    expr = "COALESCE(o.paid_at, o.created_at)"
    bucket = _time_bucket(expr, time_window)
    limit = _result_limit(time_window, 8)
    user_join, channel_clause = _channel_join_and_filter(channel_filter)

    return f"""
SELECT
    {bucket} AS week_start,
    ROUND(AVG(COALESCE(o.paid_amount, o.total_amount)), 2) AS avg_order_value,
    COUNT(*) AS paid_orders
FROM biz.orders AS o
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
{_time_condition(expr, time_window)}
{channel_clause}
GROUP BY 1
ORDER BY 1 DESC
LIMIT {limit}
""".strip()


def _build_avg_order_value_breakdown_sql(
    *,
    breakdown: str,
    time_window: dict[str, Any] | None,
    channel_filter: str | None = None,
) -> str | None:
    dimension = _dimension_config(breakdown)
    if dimension is None:
        return None

    user_join, channel_clause = _channel_join_and_filter(channel_filter, dimension["require_user_join"])
    time_condition = _time_condition("COALESCE(o.paid_at, o.created_at)", time_window)

    return f"""
SELECT
    {dimension['select']},
    ROUND(AVG(COALESCE(o.paid_amount, o.total_amount)), 2) AS avg_order_value,
    COUNT(*) AS paid_orders,
    ROUND(SUM(COALESCE(o.paid_amount, 0)), 2) AS gmv
FROM biz.orders AS o
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
{time_condition}
{channel_clause}
GROUP BY {dimension['group']}
ORDER BY avg_order_value DESC NULLS LAST
LIMIT 10
""".strip()


def _build_avg_order_value_comparison_sql(
    *,
    comparison: str,
    channel_filter: str | None = None,
) -> str | None:
    compare_cfg = _comparison_window_config(comparison, "COALESCE(o.paid_at, o.created_at)")
    if compare_cfg is None:
        return None

    user_join, channel_clause = _channel_join_and_filter(channel_filter)
    return f"""
SELECT
    {compare_cfg['case_expr']} AS period_label,
    ROUND(AVG(COALESCE(o.paid_amount, o.total_amount)), 2) AS avg_order_value,
    COUNT(*) AS paid_orders,
    ROUND(SUM(COALESCE(o.paid_amount, 0)), 2) AS gmv
FROM biz.orders AS o
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
  AND {compare_cfg['where_expr']}
  {channel_clause}
GROUP BY 1
HAVING {compare_cfg['case_expr']} IS NOT NULL
ORDER BY {compare_cfg['order_expr']}
""".strip()


def _build_orders_gmv_trend_sql(
    *,
    time_window: dict[str, Any] | None,
    channel_filter: str | None = None,
) -> str:
    expr = "COALESCE(o.paid_at, o.created_at)"
    bucket = _time_bucket(expr, time_window)
    limit = _result_limit(time_window, 8)
    user_join, channel_clause = _channel_join_and_filter(channel_filter)

    return f"""
SELECT
    {bucket} AS week_start,
    COUNT(*) AS order_count,
    ROUND(SUM(COALESCE(o.paid_amount, 0)), 2) AS gmv,
    ROUND(AVG(COALESCE(o.paid_amount, 0)), 2) AS avg_order_value
FROM biz.orders AS o
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
{_time_condition(expr, time_window)}
{channel_clause}
GROUP BY 1
ORDER BY 1 DESC
LIMIT {limit}
""".strip()


def _build_orders_overview_breakdown_sql(
    *,
    breakdown: str,
    time_window: dict[str, Any] | None,
    channel_filter: str | None = None,
) -> str | None:
    dimension = _dimension_config(breakdown)
    if dimension is None:
        return None

    user_join, channel_clause = _channel_join_and_filter(channel_filter, dimension["require_user_join"])
    time_condition = _time_condition("COALESCE(o.paid_at, o.created_at)", time_window)

    return f"""
SELECT
    {dimension['select']},
    COUNT(DISTINCT o.order_id) AS order_count,
    ROUND(SUM(COALESCE(o.paid_amount, 0)), 2) AS gmv,
    ROUND(AVG(COALESCE(o.paid_amount, 0)), 2) AS avg_order_value
FROM biz.orders AS o
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
{time_condition}
{channel_clause}
GROUP BY {dimension['group']}
ORDER BY gmv DESC NULLS LAST
LIMIT 10
""".strip()


def _build_orders_gmv_comparison_sql(
    *,
    comparison: str,
    channel_filter: str | None = None,
) -> str | None:
    compare_cfg = _comparison_window_config(comparison, "COALESCE(o.paid_at, o.created_at)")
    if compare_cfg is None:
        return None

    user_join, channel_clause = _channel_join_and_filter(channel_filter)
    period_case = compare_cfg["case_expr"]

    return f"""
SELECT
    {period_case} AS period_label,
    COUNT(*) AS order_count,
    ROUND(SUM(COALESCE(o.paid_amount, 0)), 2) AS gmv,
    ROUND(AVG(COALESCE(o.paid_amount, 0)), 2) AS avg_order_value
FROM biz.orders AS o
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
  AND {compare_cfg['where_expr']}
  {channel_clause}
GROUP BY 1
HAVING {period_case} IS NOT NULL
ORDER BY {compare_cfg['order_expr']}
""".strip()


def _build_category_sales_sql(
    *,
    time_window: dict[str, Any] | None = None,
    channel_filter: str | None = None,
) -> str:
    user_join, channel_clause = _channel_join_and_filter(channel_filter)
    time_condition = _time_condition("COALESCE(o.paid_at, o.created_at)", time_window)

    return f"""
SELECT
    c.name AS category_name,
    ROUND(SUM(oi.quantity * oi.unit_price), 2) AS sales_amount,
    SUM(oi.quantity) AS units_sold
FROM biz.order_items AS oi
JOIN biz.products AS p ON p.product_id = oi.product_id
JOIN biz.categories AS c ON c.category_id = p.category_id
JOIN biz.orders AS o ON o.order_id = oi.order_id
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
{time_condition}
{channel_clause}
GROUP BY c.name
ORDER BY sales_amount DESC
LIMIT 10
""".strip()


def _build_campaign_gmv_sql(
    *,
    time_window: dict[str, Any] | None = None,
    channel_filter: str | None = None,
) -> str:
    user_join, channel_clause = _channel_join_and_filter(channel_filter)
    time_condition = _time_condition("COALESCE(o.paid_at, o.created_at)", time_window)

    return f"""
SELECT
    c.name AS campaign_name,
    c.type AS campaign_type,
    COUNT(DISTINCT oc.order_id) AS order_count,
    ROUND(SUM(COALESCE(o.paid_amount, 0)), 2) AS gmv
FROM biz.order_campaigns AS oc
JOIN biz.campaigns AS c ON c.campaign_id = oc.campaign_id
JOIN biz.orders AS o ON o.order_id = oc.order_id
{user_join}
WHERE o.order_status IN ('paid', 'shipped', 'completed')
{time_condition}
{channel_clause}
GROUP BY c.name, c.type
ORDER BY gmv DESC
LIMIT 10
""".strip()


def _build_repurchase_rate_sql(
    *,
    time_window: dict[str, Any] | None = None,
    channel_filter: str | None = None,
    breakdown: str | None = None,
) -> str | None:
    if breakdown:
        dimension = _dimension_config(breakdown)
        if dimension is None:
            return None
        user_join, channel_clause = _channel_join_and_filter(channel_filter, dimension["require_user_join"])
        time_condition = _time_condition("COALESCE(o.paid_at, o.created_at)", time_window)
        return f"""
WITH user_order_counts AS (
    SELECT
        o.user_id,
        {dimension['select']},
        COUNT(*) AS order_count
    FROM biz.orders AS o
    {user_join}
    WHERE o.order_status IN ('paid', 'shipped', 'completed')
    {time_condition}
    {channel_clause}
    GROUP BY o.user_id, {dimension['group']}
)
SELECT
    {dimension['label']},
    COUNT(*) AS total_order_users,
    COUNT(*) FILTER (WHERE order_count >= 2) AS repeat_buyers,
    ROUND(
        COUNT(*) FILTER (WHERE order_count >= 2)::numeric
        / NULLIF(COUNT(*), 0),
        4
    ) AS repurchase_rate
FROM user_order_counts
GROUP BY {dimension['label']}
ORDER BY repurchase_rate DESC NULLS LAST
LIMIT 10
""".strip()

    user_join, channel_clause = _channel_join_and_filter(channel_filter)
    time_condition = _time_condition("COALESCE(o.paid_at, o.created_at)", time_window)
    return f"""
WITH user_order_counts AS (
    SELECT
        o.user_id,
        COUNT(*) AS order_count
    FROM biz.orders AS o
    {user_join}
    WHERE o.order_status IN ('paid', 'shipped', 'completed')
    {time_condition}
    {channel_clause}
    GROUP BY o.user_id
)
SELECT
    COUNT(*) AS total_order_users,
    COUNT(*) FILTER (WHERE order_count >= 2) AS repeat_buyers,
    ROUND(
        COUNT(*) FILTER (WHERE order_count >= 2)::numeric
        / NULLIF(COUNT(*), 0),
        4
    ) AS repurchase_rate
FROM user_order_counts
""".strip()


def _build_followup_sql(followup_details: dict[str, Any]) -> str | None:
    metric = followup_details.get("metric")
    breakdown = followup_details.get("breakdown")
    channel_filter = followup_details.get("channel_filter")
    comparison = followup_details.get("comparison")

    if metric == "refund_rate":
        if comparison:
            return _build_refund_rate_comparison_sql(comparison=comparison, channel_filter=channel_filter)
        if breakdown:
            return _build_refund_rate_breakdown_sql(
                breakdown=breakdown,
                time_window=_time_window_or_default(followup_details, default_count=30, default_unit="day"),
                channel_filter=channel_filter,
            )
        return _build_refund_rate_trend_sql(
            time_window=_time_window_or_default(followup_details, default_count=8, default_unit="week"),
            channel_filter=channel_filter,
        )

    if metric == "avg_order_value":
        if comparison:
            return _build_avg_order_value_comparison_sql(comparison=comparison, channel_filter=channel_filter)
        if breakdown:
            return _build_avg_order_value_breakdown_sql(
                breakdown=breakdown,
                time_window=_time_window_or_default(followup_details, default_count=30, default_unit="day"),
                channel_filter=channel_filter,
            )
        return _build_avg_order_value_trend_sql(
            time_window=_time_window_or_default(followup_details, default_count=8, default_unit="week"),
            channel_filter=channel_filter,
        )

    if metric in {"orders_gmv_trend", "channel_overview"}:
        if comparison:
            return _build_orders_gmv_comparison_sql(comparison=comparison, channel_filter=channel_filter)
        if breakdown:
            return _build_orders_overview_breakdown_sql(
                breakdown=breakdown,
                time_window=_time_window_or_default(followup_details, default_count=30, default_unit="day"),
                channel_filter=channel_filter,
            )
        if metric == "channel_overview":
            return _build_orders_overview_breakdown_sql(
                breakdown="channel",
                time_window=followup_details.get("time_window") or followup_details.get("base_time_window"),
                channel_filter=channel_filter,
            )
        return _build_orders_gmv_trend_sql(
            time_window=_time_window_or_default(followup_details, default_count=8, default_unit="week"),
            channel_filter=channel_filter,
        )

    if metric == "category_sales":
        return _build_category_sales_sql(
            time_window=followup_details.get("time_window") or followup_details.get("base_time_window"),
            channel_filter=channel_filter,
        )

    if metric == "campaign_gmv":
        return _build_campaign_gmv_sql(
            time_window=followup_details.get("time_window") or followup_details.get("base_time_window"),
            channel_filter=channel_filter,
        )

    if metric == "repurchase_rate":
        return _build_repurchase_rate_sql(
            time_window=followup_details.get("time_window") or followup_details.get("base_time_window"),
            channel_filter=channel_filter,
            breakdown=breakdown,
        )

    return None


def _build_sql(question: str, followup_details: dict[str, Any] | None = None) -> str:
    if followup_details:
        followup_sql = _build_followup_sql(followup_details)
        if followup_sql:
            return followup_sql

    q = question.lower()

    if "退款率" in question or "refund rate" in q:
        return _build_refund_rate_trend_sql(time_window={"count": 8, "unit": "week"})

    if "渠道" in question or "channel" in q:
        return _build_orders_overview_breakdown_sql(breakdown="channel", time_window=None) or ""

    if "品类" in question or "类目" in question or "category" in q or "categories" in q:
        return _build_category_sales_sql()

    if "活动" in question or "campaign" in q:
        return _build_campaign_gmv_sql()

    if "复购" in question or "repurchase" in q:
        return _build_repurchase_rate_sql() or ""

    if "客单价" in question or "average order value" in q or "aov" in q:
        return _build_avg_order_value_trend_sql(time_window={"count": 8, "unit": "week"})

    return _build_orders_gmv_trend_sql(time_window={"count": 8, "unit": "week"})


def _strip_code_fences(content: str) -> str:
    text_value = content.strip()
    if text_value.startswith("```"):
        lines = text_value.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text_value = "\n".join(lines).strip()
    return text_value


def _extract_json_object(content: str) -> dict[str, Any]:
    cleaned = _strip_code_fences(content)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM 未返回 JSON 对象")

    parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("LLM 返回的 JSON 负载必须是对象")
    return parsed


def _extract_sql_statement(content: str) -> str:
    cleaned = _strip_code_fences(content)
    lower_cleaned = cleaned.lower()
    with_index = lower_cleaned.find("with ")
    select_index = lower_cleaned.find("select ")

    start_candidates = [index for index in (with_index, select_index) if index >= 0]
    if not start_candidates:
        return cleaned.strip()

    start = min(start_candidates)
    sql = cleaned[start:].strip()
    if sql.endswith("```"):
        sql = sql[:-3].strip()
    return sql


def _extract_sql(content: str) -> str:
    cleaned = _strip_code_fences(content)
    if cleaned.startswith("{"):
        try:
            payload = _extract_json_object(cleaned)
            sql = payload.get("sql")
            if isinstance(sql, str) and sql.strip():
                return sql.strip()
        except Exception:
            pass

    return _extract_sql_statement(cleaned)


def _select_metric_column(rows: list[dict[str, Any]], question: str) -> str | None:
    sample = rows[0]
    numeric_columns = [key for key, value in sample.items() if isinstance(value, (int, float))]

    for column_name, keywords in QUESTION_METRIC_HINTS:
        if column_name in sample and _contains_any(question, keywords):
            return column_name

    for preferred in (
        "refund_rate",
        "gmv",
        "sales_amount",
        "avg_order_value",
        "repurchase_rate",
        "refund_amount",
        "units_sold",
        "order_count",
    ):
        if preferred in sample:
            return preferred

    return numeric_columns[0] if numeric_columns else None


def _select_dimension_column(rows: list[dict[str, Any]]) -> str:
    sample = rows[0]
    for preferred in DIMENSION_PRIORITY:
        if preferred in sample:
            return preferred

    string_columns = [key for key, value in sample.items() if isinstance(value, str) and value is not None]
    if string_columns:
        return string_columns[0]

    return next(iter(sample))


def _build_python_code(rows: list[dict[str, Any]], question: str) -> tuple[str | None, str | None]:
    if not rows:
        return None, None

    x_col = _select_dimension_column(rows)
    y_col = _select_metric_column(rows, question)
    if y_col is None or x_col == y_col:
        return None, None

    chart_type = "line" if x_col in {"week_start", "month", "day"} else "bar"
    plot_func = "px.line" if chart_type == "line" else "px.bar"
    rows_json = json.dumps(rows, ensure_ascii=False)

    code = f"""
import pandas as pd
import plotly.express as px

rows = {rows_json}
_df = pd.DataFrame(rows)
_fig = {plot_func}(_df, x="{x_col}", y="{y_col}", title="自动生成分析图")
"""
    return code.strip(), chart_type


def _build_report(state: AgentState) -> str:
    if state.status == "rejected":
        reason = state.reject_reason or "当前问题超出数据范围。"
        title = "## Unsupported Question" if not _contains_cjk(state.question) else "## 无法直接回答"
        return f"{title}\n\n- {reason}"

    if state.error:
        return f"## Analysis Failed\n\n- Error: {state.error}"

    if not state.sql_result:
        return "## Analysis Result\n\n- No data matched the current question."

    first = state.sql_result[0]
    bullet_lines = [f"- Selected tables: {', '.join(state.selected_tables)}"]

    if state.prior_question and state.followup_details:
        bullet_lines.append(f"- Follow-up based on previous question: {state.prior_question}")

    if "refund_rate" in first:
        bullet_lines.append(
            f"- Latest refund rate: {float(first['refund_rate']) * 100:.2f}% on {first.get('week_start', first.get('period_label', 'latest window'))}"
        )
    elif "gmv" in first:
        bullet_lines.append(f"- Top GMV value: {first['gmv']}")
    elif "sales_amount" in first:
        bullet_lines.append(
            f"- Top category: {first.get('category_name', 'N/A')} with sales {first['sales_amount']}"
        )
    else:
        first_key = next(iter(first))
        bullet_lines.append(f"- Primary result: {first_key} = {first[first_key]}")

    bullet_lines.append(f"- Returned rows: {len(state.sql_result)}")
    if state.chart_type and state.chart_json is not None:
        bullet_lines.append(f"- Chart generated: {state.chart_type}")

    return "## Analysis Result\n\n" + "\n".join(bullet_lines)


def _build_report_v2(state: AgentState) -> str:
    use_zh = _contains_cjk(state.question)

    if state.status == "rejected":
        reason = state.reject_reason or ("当前问题超出数据范围。" if use_zh else "The requested metric is outside the current dataset scope.")
        title = "## Unsupported Question" if not use_zh else "## 当前问题超出数据范围"
        return f"{title}\n\n- {reason}"

    if state.error:
        title = "## Analysis Failed" if not use_zh else "## 分析失败"
        label = "Error" if not use_zh else "错误"
        return f"{title}\n\n- {label}: {state.error}"

    if not state.sql_result:
        return "## Analysis Result\n\n- No data matched the current question." if not use_zh else "## 分析结果\n\n- 当前筛选条件下没有命中数据。"

    rows = state.sql_result
    dimension = _select_dimension_column(rows)
    metrics = _select_report_metric_columns(rows, state.question)
    title = _build_report_title_v2(state, dimension, metrics, use_zh)
    summary_lines = _build_report_summary_lines_v2(rows, dimension, metrics, use_zh)
    scope_lines = _build_report_scope_lines_v2(state, use_zh)

    heading_summary = "## Summary" if not use_zh else "## 摘要"
    heading_scope = "## Scope" if not use_zh else "## 范围"

    sections = [f"# {title}", "", heading_summary]
    sections.extend(f"- {line}" for line in summary_lines)
    sections.extend(["", heading_scope])
    sections.extend(f"- {line}" for line in scope_lines)
    return "\n".join(sections)


def _select_report_metric_columns(rows: list[dict[str, Any]], question: str) -> list[str]:
    sample = rows[0]
    if "gmv" in sample and "avg_order_value" in sample:
        return ["gmv", "avg_order_value"]

    metrics: list[str] = []
    preferred_order = [
        "refund_rate",
        "gmv",
        "avg_order_value",
        "sales_amount",
        "repurchase_rate",
        "refund_amount",
        "units_sold",
        "paid_orders",
        "order_count",
    ]
    preferred = _select_metric_column(rows, question)
    if preferred and preferred in sample:
        metrics.append(preferred)
    for column in preferred_order:
        if column in sample and column not in metrics:
            metrics.append(column)
    if not metrics:
        metrics = [key for key, value in sample.items() if isinstance(value, (int, float))]
    return metrics[:2]


def _humanize_column_name_v2(column: str, use_zh: bool) -> str:
    labels_en = {
        "refund_rate": "refund rate",
        "gmv": "GMV",
        "avg_order_value": "average order value",
        "sales_amount": "sales amount",
        "repurchase_rate": "repurchase rate",
        "refund_amount": "refund amount",
        "units_sold": "units sold",
        "paid_orders": "paid orders",
        "order_count": "order count",
        "week_start": "week",
        "month": "month",
        "day": "day",
        "channel": "channel",
        "category_name": "category",
        "campaign_name": "campaign",
        "province": "province",
        "city": "city",
        "city_tier": "city tier",
        "period_label": "period",
    }
    labels_zh = {
        "refund_rate": "退款率",
        "gmv": "GMV",
        "avg_order_value": "客单价",
        "sales_amount": "销售额",
        "repurchase_rate": "复购率",
        "refund_amount": "退款金额",
        "units_sold": "销量",
        "paid_orders": "支付订单数",
        "order_count": "订单数",
        "week_start": "周",
        "month": "月份",
        "day": "日期",
        "channel": "渠道",
        "category_name": "品类",
        "campaign_name": "活动",
        "province": "省份",
        "city": "城市",
        "city_tier": "城市层级",
        "period_label": "周期",
    }
    mapping = labels_zh if use_zh else labels_en
    return mapping.get(column, column.replace("_", " "))


def _format_metric_value_v2(column: str, value: Any) -> str:
    if value is None:
        return "N/A"
    if column in {"refund_rate", "repurchase_rate"} and isinstance(value, (int, float)):
        return f"{float(value) * 100:.2f}%"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


def _format_dimension_value_v2(value: Any) -> str:
    if value is None:
        return "N/A"
    text_value = str(value)
    if "T" in text_value:
        return text_value.split("T", 1)[0]
    if "_" in text_value:
        return text_value.replace("_", " ")
    return text_value


def _humanize_chart_type(chart_type: str | None, use_zh: bool) -> str:
    if not chart_type:
        return "无" if use_zh else "none"

    if use_zh:
        labels = {
            "bar": "柱状图",
            "line": "折线图",
            "scatter": "散点图",
        }
        return labels.get(chart_type, chart_type)

    return chart_type


def _build_report_title_v2(
    state: AgentState,
    dimension: str,
    metrics: list[str],
    use_zh: bool,
) -> str:
    metric_labels = [_humanize_column_name_v2(column, use_zh) for column in metrics]
    dimension_label = _humanize_column_name_v2(dimension, use_zh)
    metric_part = "、".join(metric_labels) if use_zh else " and ".join(metric_labels)

    if dimension in {"week_start", "month", "day", "period_label"}:
        base = f"{metric_part}趋势" if use_zh else f"{metric_part} Trend"
    else:
        base = f"{metric_part}按{dimension_label}分布" if use_zh else f"{metric_part} by {dimension_label.title()}"

    channel_filter = state.followup_details.get("channel_filter")
    if isinstance(channel_filter, str) and channel_filter:
        return f"{base}（{channel_filter}）" if use_zh else f"{base} for {channel_filter}"
    return base


def _build_report_summary_lines_v2(
    rows: list[dict[str, Any]],
    dimension: str,
    metrics: list[str],
    use_zh: bool,
) -> list[str]:
    first = rows[0]
    primary_metric = metrics[0] if metrics else None

    if primary_metric is None:
        first_key = next(iter(first))
        return [f"首行结果显示 {first_key} = {first[first_key]}。" if use_zh else f"The first row shows {first_key} = {first[first_key]}."]

    lines: list[str] = []
    if dimension in {"week_start", "month", "day", "period_label"}:
        latest = rows[-1]
        peak = max(rows, key=lambda row: row.get(primary_metric) if isinstance(row.get(primary_metric), (int, float)) else float("-inf"))
        latest_dim = _format_dimension_value_v2(latest.get(dimension))
        peak_dim = _format_dimension_value_v2(peak.get(dimension))
        latest_value = _format_metric_value_v2(primary_metric, latest.get(primary_metric))
        peak_value = _format_metric_value_v2(primary_metric, peak.get(primary_metric))
        metric_label = _humanize_column_name_v2(primary_metric, use_zh)
        if use_zh:
            lines.append(f"最新{metric_label}为 {latest_value}，对应{_humanize_column_name_v2(dimension, use_zh)} {latest_dim}。")
            lines.append(f"峰值出现在 {peak_dim}，{metric_label}为 {peak_value}。")
        else:
            lines.append(f"Latest {metric_label} is {latest_value} in {latest_dim}.")
            lines.append(f"Peak {metric_label} is {peak_value} in {peak_dim}.")
    else:
        top = rows[0]
        metric_label = _humanize_column_name_v2(primary_metric, use_zh)
        dim_label = _humanize_column_name_v2(dimension, use_zh)
        top_dim = _format_dimension_value_v2(top.get(dimension))
        top_value = _format_metric_value_v2(primary_metric, top.get(primary_metric))
        if use_zh:
            lines.append(f"按{dim_label}看，{top_dim}的{metric_label}最高，为 {top_value}。")
        else:
            lines.append(f"By {dim_label}, {top_dim} ranks first with {metric_label} at {top_value}.")
        if len(rows) > 1:
            second = rows[1]
            second_dim = _format_dimension_value_v2(second.get(dimension))
            second_value = _format_metric_value_v2(primary_metric, second.get(primary_metric))
            if use_zh:
                lines.append(f"第二名是 {second_dim}，{metric_label}为 {second_value}。")
            else:
                lines.append(f"The second highest group is {second_dim} at {second_value}.")

    if len(metrics) > 1:
        secondary_metric = metrics[1]
        secondary_label = _humanize_column_name_v2(secondary_metric, use_zh)
        anchor_row = rows[-1] if dimension in {"week_start", "month", "day", "period_label"} else rows[0]
        secondary_value = _format_metric_value_v2(secondary_metric, anchor_row.get(secondary_metric))
        anchor_dim = _format_dimension_value_v2(anchor_row.get(dimension))
        if use_zh:
            lines.append(f"{anchor_dim}对应的{secondary_label}为 {secondary_value}。")
        else:
            lines.append(f"In {anchor_dim}, {secondary_label} is {secondary_value}.")

    return lines[:3]


def _build_report_scope_lines_v2(state: AgentState, use_zh: bool) -> list[str]:
    lines: list[str] = []
    if use_zh:
        lines.append(f"涉及表：{', '.join(state.selected_tables)}。")
        lines.append(f"返回行数：{len(state.sql_result)}。")
        if state.chart_type and state.chart_json is not None:
            lines.append(f"图表类型：{_humanize_chart_type(state.chart_type, use_zh)}。")
    else:
        lines.append(f"Tables used: {', '.join(state.selected_tables)}.")
        lines.append(f"Rows returned: {len(state.sql_result)}.")
        if state.chart_type and state.chart_json is not None:
            lines.append(f"Chart type: {_humanize_chart_type(state.chart_type, use_zh)}.")
    return lines


def _collapse_repeated_words(text_value: str) -> str:
    pattern = re.compile(r"\b([A-Za-z][A-Za-z0-9_-]*)\b(?:\s+\1\b)+", flags=re.IGNORECASE)
    previous = None
    current = text_value
    while previous != current:
        previous = current
        current = pattern.sub(r"\1", current)
    return current


def _clean_report_text(report: str) -> str:
    cleaned = _strip_code_fences(report)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _collapse_repeated_words(cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _report_has_low_quality_signals(report: str) -> bool:
    lowered = report.lower()
    if not report.strip():
        return True
    if not report.lstrip().startswith("#"):
        return True
    if re.search(r"\b([A-Za-z][A-Za-z0-9_-]*)\b(?:\s+\1\b){1,}", report, flags=re.IGNORECASE):
        return True
    if "the main number" in lowered:
        return True
    if "this report analyzes" in lowered:
        return True
    if "this report report" in lowered:
        return True
    return False


def sandbox_ready(image: str) -> bool:
    if shutil.which("docker") is None:
        return False

    inspect = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True,
        text=True,
        check=False,
    )
    return inspect.returncode == 0


async def _try_llm_table_selection(question: str) -> tuple[list[str] | None, int]:
    settings = get_settings()
    if not settings.llm_enabled:
        return None, 0

    response = await chat_completion(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        messages=build_schema_selection_messages(question, build_biz_table_catalog()),
        timeout_seconds=settings.llm_timeout_seconds,
        temperature=settings.llm_temperature,
        max_tokens=200,
    )
    payload = _extract_json_object(response.content)
    tables = payload.get("tables", [])
    if not isinstance(tables, list):
        raise ValueError("LLM 选表结果必须返回列表")
    return _sanitize_table_names(str(item) for item in tables), response.total_tokens


async def _try_llm_sql(question: str, selected_tables: list[str]) -> tuple[str | None, int]:
    settings = get_settings()
    if not settings.llm_enabled:
        return None, 0

    response = await chat_completion(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        messages=build_nl2sql_messages(
            question=question,
            schema_context=build_biz_schema_context(selected_tables),
            current_date=datetime.now(UTC).date().isoformat(),
        ),
        timeout_seconds=settings.llm_timeout_seconds,
        temperature=settings.llm_temperature,
        max_tokens=700,
    )
    return _extract_sql(response.content), response.total_tokens


async def _try_llm_fix_sql(
    question: str,
    selected_tables: list[str],
    failed_sql: str,
    sql_error: str,
) -> tuple[str | None, int]:
    settings = get_settings()
    if not settings.llm_enabled:
        return None, 0

    response = await chat_completion(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        messages=build_fix_sql_messages(
            question=question,
            schema_context=build_biz_schema_context(selected_tables),
            failed_sql=failed_sql,
            sql_error=sql_error,
            current_date=datetime.now(UTC).date().isoformat(),
        ),
        timeout_seconds=settings.llm_timeout_seconds,
        temperature=settings.llm_temperature,
        max_tokens=700,
    )
    return _extract_sql(response.content), response.total_tokens


async def _try_llm_report(state: AgentState) -> tuple[str | None, int]:
    settings = get_settings()
    if not settings.llm_enabled or state.error or not state.sql_result or not state.generated_sql:
        return None, 0

    rows = state.sql_result[:8]
    draft_report = _build_report_v2(state)
    response = await chat_completion(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        messages=build_report_messages(
            question=_analysis_question(state),
            selected_tables=state.selected_tables,
            sql=state.generated_sql,
            rows=rows,
            chart_type=state.chart_type,
            draft_report=draft_report,
        ),
        timeout_seconds=settings.llm_timeout_seconds,
        temperature=0.0,
        max_tokens=260,
    )
    report = _clean_report_text(response.content)
    if _report_has_low_quality_signals(report):
        return None, response.total_tokens
    return report, response.total_tokens


async def resolve_followup_node(state: AgentState, db: AsyncSession) -> AgentState:
    started = time.monotonic()
    followup_request = _parse_followup_request(state.question)
    if not followup_request:
        _record_step(state, "resolve_followup", started, {"applied": False, "reason": "not_followup"})
        return state

    prior_context = await _load_prior_context(db, state.session_id, state.trace_id)
    if prior_context is None:
        _record_step(state, "resolve_followup", started, {"applied": False, "reason": "no_prior_context"})
        return state

    previous_question = str(prior_context.get("question") or "").strip()
    if not previous_question:
        _record_step(state, "resolve_followup", started, {"applied": False, "reason": "missing_prior_question"})
        return state

    metric = _infer_metric_from_question(previous_question)
    if metric is None:
        _record_step(state, "resolve_followup", started, {"applied": False, "reason": "unknown_prior_metric"})
        return state

    followup_details = dict(followup_request)
    followup_details["metric"] = metric
    followup_details["base_time_window"] = _extract_time_window(previous_question)

    state.prior_question = previous_question
    state.prior_final_sql = prior_context.get("final_sql")
    state.followup_details = followup_details
    state.effective_question = _compose_followup_question(previous_question, state.question, followup_details)

    _record_step(
        state,
        "resolve_followup",
        started,
        {
            "applied": True,
            "metric": metric,
            "previous_question": previous_question,
            "effective_question": state.effective_question,
        },
    )
    return state


async def select_schema_node(state: AgentState) -> AgentState:
    started = time.monotonic()
    method = "rule"
    analysis_question = _analysis_question(state)
    reject_reason = _detect_reject_reason(analysis_question)
    if reject_reason:
        state.status = "rejected"
        state.reject_reason = reject_reason
        state.selected_tables = []
        _record_step(
            state,
            "select_schema",
            started,
            {"method": "rule_reject", "reason": reject_reason},
        )
        return state

    try:
        tables, tokens = await _try_llm_table_selection(analysis_question)
        if tables:
            merged_tables = _sanitize_table_names([*tables, *_infer_tables(analysis_question)])
            state.selected_tables = merged_tables
            state.llm_tokens += tokens
            method = "llm"
        else:
            state.selected_tables = _infer_tables(analysis_question)
    except Exception as exc:
        logger.warning("schema selection fell back to rule mode: %s", exc)
        state.selected_tables = _infer_tables(analysis_question)
        method = f"fallback:{type(exc).__name__}"

    _record_step(
        state,
        "select_schema",
        started,
        {"method": method, "selected_tables": state.selected_tables},
    )
    return state


async def nl2sql_node(state: AgentState) -> AgentState:
    started = time.monotonic()
    if state.status == "rejected":
        _record_step(state, "nl2sql", started, {"skipped": "rejected"})
        return state

    analysis_question = _analysis_question(state)
    if state.followup_details:
        followup_sql = _build_followup_sql(state.followup_details)
        if followup_sql:
            state.generated_sql = followup_sql
            _record_step(
                state,
                "nl2sql",
                started,
                {"method": "followup_rule_template", "sql": state.generated_sql},
            )
            return state
    elif _should_prefer_rule_sql(analysis_question):
        state.generated_sql = _build_sql(analysis_question)
        _record_step(
            state,
            "nl2sql",
            started,
            {"method": "rule_template", "sql": state.generated_sql},
        )
        return state

    method = "rule"

    try:
        sql, tokens = await _try_llm_sql(analysis_question, state.selected_tables)
        if sql:
            state.generated_sql = sql
            state.llm_tokens += tokens
            method = "llm"
        else:
            state.generated_sql = _build_sql(analysis_question, state.followup_details or None)
    except Exception as exc:
        logger.warning("nl2sql fell back to rule mode: %s", exc)
        state.generated_sql = _build_sql(analysis_question, state.followup_details or None)
        method = f"fallback:{type(exc).__name__}"

    _record_step(
        state,
        "nl2sql",
        started,
        {"method": method, "sql": state.generated_sql},
    )
    return state


async def execute_sql_node(state: AgentState, db: AsyncSession) -> AgentState:
    started = time.monotonic()
    if state.status == "rejected":
        _record_step(state, "execute_sql", started, {"skipped": "rejected"})
        return state

    if not state.generated_sql:
        state.error = "SQL was not generated"
        state.status = "error"
        _record_step(state, "execute_sql", started, {"error": state.error})
        return state

    state.sql_attempts += 1
    try:
        validate_sql(state.generated_sql)
        async with db.begin_nested():
            result = await db.execute(text(state.generated_sql))
            rows = result.mappings().all()
        state.sql_result = [
            {key: _serialize_value(value) for key, value in row.items()} for row in rows
        ]
        state.status = "running"
        state.error = None
        _record_step(
            state,
            "execute_sql",
            started,
            {"attempt": state.sql_attempts, "rows": len(state.sql_result), "preview": state.sql_result[:3]},
        )
    except SQLValidationError as exc:
        state.error = str(exc)
        state.status = "error"
        _record_step(state, "execute_sql", started, {"attempt": state.sql_attempts, "error": state.error})
    except Exception as exc:
        await db.rollback()
        state.error = str(exc)
        state.status = "error"
        _record_step(state, "execute_sql", started, {"attempt": state.sql_attempts, "error": state.error})
    return state


async def fix_sql_node(state: AgentState, max_retries: int = 3) -> AgentState:
    started = time.monotonic()
    if state.status == "rejected":
        _record_step(state, "fix_sql", started, {"skipped": "rejected"})
        return state

    if state.status != "error":
        _record_step(state, "fix_sql", started, {"skipped": "not_error"})
        return state

    if state.retries >= max_retries:
        _record_step(
            state,
            "fix_sql",
            started,
            {"skipped": "retry_limit_reached", "retries": state.retries, "max_retries": max_retries},
        )
        return state

    state.retries += 1
    method = "rule"
    previous_error = state.error or "unknown SQL error"
    previous_sql = state.generated_sql or ""
    analysis_question = _analysis_question(state)

    if state.followup_details:
        followup_sql = _build_followup_sql(state.followup_details)
        if followup_sql:
            state.generated_sql = followup_sql
            state.status = "running"
            state.error = None
            _record_step(
                state,
                "fix_sql",
                started,
                {"method": "followup_rule_recovery", "retry": state.retries, "sql": state.generated_sql},
            )
            return state
    elif _should_prefer_rule_sql(analysis_question):
        state.generated_sql = _build_sql(analysis_question)
        state.status = "running"
        state.error = None
        _record_step(
            state,
            "fix_sql",
            started,
            {"method": "rule_recovery", "retry": state.retries, "sql": state.generated_sql},
        )
        return state

    try:
        fixed_sql, tokens = await _try_llm_fix_sql(
            question=analysis_question,
            selected_tables=state.selected_tables,
            failed_sql=previous_sql,
            sql_error=previous_error,
        )
        if fixed_sql:
            state.generated_sql = fixed_sql
            state.llm_tokens += tokens
            method = "llm"
        else:
            state.generated_sql = _build_sql(analysis_question, state.followup_details or None)
    except Exception as exc:
        logger.warning("sql repair fell back to rule mode: %s", exc)
        state.generated_sql = _build_sql(analysis_question, state.followup_details or None)
        method = f"fallback:{type(exc).__name__}"

    state.status = "running"
    state.error = None
    _record_step(
        state,
        "fix_sql",
        started,
        {"method": method, "retry": state.retries, "sql": state.generated_sql},
    )
    return state


async def execute_python_node(state: AgentState, image: str) -> AgentState:
    started = time.monotonic()
    if state.status == "rejected":
        state.chart_type = None
        state.chart_json = None
        _record_step(state, "execute_python", started, {"skipped": "rejected"})
        return state

    code, chart_type = _build_python_code(state.sql_result, _analysis_question(state))
    state.python_code = code
    state.chart_type = chart_type

    if code is None:
        state.chart_type = None
        _record_step(state, "execute_python", started, {"skipped": True})
        return state

    if not sandbox_ready(image):
        state.chart_type = None
        _record_step(state, "execute_python", started, {"skipped": "sandbox image unavailable"})
        return state

    result = await run_in_sandbox(code, image=image)
    if result.status == "ok":
        state.chart_json = result.chart_json
        if result.chart_json is None:
            state.chart_type = None
        _record_step(
            state,
            "execute_python",
            started,
            {"chart_type": chart_type, "stdout": result.stdout},
        )
    else:
        state.chart_type = None
        _record_step(
            state,
            "execute_python",
            started,
            {"status": result.status, "error": result.error},
        )
    return state


async def generate_report_node(state: AgentState) -> AgentState:
    started = time.monotonic()
    if state.status == "rejected":
        state.generated_sql = None
        state.sql_result = []
        state.chart_type = None
        state.chart_json = None
        state.report_md = _build_report_v2(state)
        _record_step(
            state,
            "generate_report",
            started,
            {"method": "rule_reject", "report": state.report_md},
        )
        return state

    method = "heuristic"
    analysis_question = _analysis_question(state)

    if state.followup_details or _should_prefer_rule_sql(analysis_question):
        state.report_md = _build_report_v2(state)
        state.status = "error" if state.error else "success"
        _record_step(
            state,
            "generate_report",
            started,
            {"method": "heuristic_preferred", "report": state.report_md},
        )
        return state

    try:
        report_md, tokens = await _try_llm_report(state)
        if report_md:
            state.report_md = report_md
            state.llm_tokens += tokens
            method = "llm"
        else:
            state.report_md = _build_report_v2(state)
    except Exception as exc:
        logger.warning("report generation fell back to heuristic mode: %s", exc)
        state.report_md = _build_report_v2(state)
        method = f"fallback:{type(exc).__name__}"

    state.status = "error" if state.error else "success"
    _record_step(
        state,
        "generate_report",
        started,
        {"method": method, "report": state.report_md},
    )
    return state

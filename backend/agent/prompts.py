from __future__ import annotations

from typing import Any


BUSINESS_RULES = """
业务规则：
- 只能查询 biz schema 下的表。
- 只生成一条只读 PostgreSQL 语句。
- 严禁使用 INSERT、UPDATE、DELETE、DROP、ALTER、CREATE、TRUNCATE、COPY、CALL、DO。
- 严禁使用 SELECT *。
- 返回明细行时必须加 LIMIT，且 LIMIT <= 1000。
- GMV 一律使用已实现订单的 orders.paid_amount，订单状态限定为 ('paid', 'shipped', 'completed')。
- 退款率通常指同时间粒度下 approved/completed 的 refunds.amount 除以已实现 paid_amount。
- 常用关联路径：
  orders.user_id -> users.user_id
  order_items.order_id -> orders.order_id
  order_items.product_id -> products.product_id
  products.category_id -> categories.category_id
  order_campaigns.order_id -> orders.order_id
  order_campaigns.campaign_id -> campaigns.campaign_id
""".strip()


def build_schema_selection_messages(question: str, table_catalog: str) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你负责为电商经营分析问题选择最小必要表集合。"
                "仅返回 JSON，格式为 "
                '{"tables":["table_name_1","table_name_2"]}。'
            ),
        },
        {
            "role": "user",
            "content": (
                f"问题：\n{question}\n\n"
                f"可用表：\n{table_catalog}\n\n"
                "只返回确实需要的表名，并且必须与列表中的名字完全一致。"
            ),
        },
    ]


def build_nl2sql_messages(
    question: str,
    schema_context: str,
    current_date: str,
) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你是一名电商经营分析 SQL 生成器。\n"
                f"{BUSINESS_RULES}\n\n"
                "只返回一条 PostgreSQL 查询语句。"
                "不要包装成 JSON，不要附加解释。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"当前日期：{current_date}\n\n"
                f"问题：\n{question}\n\n"
                f"Schema 上下文：\n{schema_context}\n\n"
                "生成一条合法的 PostgreSQL 查询，从 WITH 或 SELECT 开始。"
            ),
        },
    ]


def build_fix_sql_messages(
    question: str,
    schema_context: str,
    failed_sql: str,
    sql_error: str,
    current_date: str,
) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你负责修复一条执行失败的电商经营分析 SQL。\n"
                f"{BUSINESS_RULES}\n\n"
                "只返回修复后的 PostgreSQL 查询语句。"
                "不要包装成 JSON，不要附加解释。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"当前日期：{current_date}\n\n"
                f"问题：\n{question}\n\n"
                f"Schema 上下文：\n{schema_context}\n\n"
                f"失败 SQL：\n{failed_sql}\n\n"
                f"数据库报错：\n{sql_error}\n\n"
                "返回修复后的 PostgreSQL 查询，从 WITH 或 SELECT 开始。"
            ),
        },
    ]


def build_report_messages(
    question: str,
    selected_tables: list[str],
    sql: str,
    rows: list[dict[str, Any]],
    chart_type: str | None,
    draft_report: str,
) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你是一名电商经营分析师。\n"
                "请把给定草稿改写成简洁、业务化的中文 Markdown 报告。\n"
                "规则：\n"
                "- 所有结论都必须以提供的结果行数据为依据。\n"
                "- 控制篇幅：1 个标题 + 2 个短小分节即可。\n"
                "- 不要重复词语或句式。\n"
                "- 不要写“本报告分析了”“核心数字是”这类空话。\n"
                "- 优先写具体发现：最新值、最高组别、峰值、对比、返回行数。\n"
                "- 不要臆测原因，也不要输出数据中没有的建议。\n"
                "- 只返回 Markdown。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"问题：\n{question}\n\n"
                f"已选表：{', '.join(selected_tables)}\n\n"
                f"最终 SQL：\n{sql}\n\n"
                f"图表类型：{chart_type or '无'}\n\n"
                f"结果行（JSON）：\n{rows}\n\n"
                f"待改写草稿：\n{draft_report}"
            ),
        },
    ]

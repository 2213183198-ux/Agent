from __future__ import annotations

from metadata_loader import build_biz_schema_context, get_biz_tables


def test_metadata_loader_exposes_biz_tables() -> None:
    tables = get_biz_tables()
    assert "orders" in tables
    assert "users" in tables


def test_build_biz_schema_context_contains_column_details() -> None:
    context = build_biz_schema_context(["orders"])
    assert "Table biz.orders" in context
    assert "order_status" in context
    assert "payment_method" in context

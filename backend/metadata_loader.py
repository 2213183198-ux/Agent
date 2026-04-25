from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from config import get_settings


@lru_cache(maxsize=1)
def load_metadata() -> dict[str, Any]:
    settings = get_settings()
    metadata_path = Path(settings.metadata_path)
    with metadata_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def get_biz_tables() -> dict[str, Any]:
    metadata = load_metadata()
    return metadata.get("schemas", {}).get("biz", {}).get("tables", {})


def _format_enum(enum_value: Any) -> str:
    if isinstance(enum_value, dict):
        return ", ".join(f"{key}={value}" for key, value in enum_value.items())
    if isinstance(enum_value, list):
        return ", ".join(str(item) for item in enum_value)
    return str(enum_value)


def build_biz_table_catalog() -> str:
    lines: list[str] = []
    for table_name, table_meta in get_biz_tables().items():
        description = table_meta.get("description", "")
        lines.append(f"- {table_name}: {description}".strip())
    return "\n".join(lines)


def build_biz_schema_context(selected_tables: list[str] | None = None) -> str:
    biz_tables = get_biz_tables()
    table_names = selected_tables or list(biz_tables.keys())
    chunks: list[str] = []

    for table_name in table_names:
        table_meta = biz_tables.get(table_name)
        if not table_meta:
            continue

        table_lines = [f"Table biz.{table_name}"]
        description = table_meta.get("description")
        if description:
            table_lines.append(f"Description: {description}")

        columns = table_meta.get("columns", {})
        for column_name, column_meta in columns.items():
            attributes = [f"type={column_meta.get('type', 'unknown')}"]
            if column_meta.get("pk"):
                attributes.append("pk")
            if column_meta.get("nullable"):
                attributes.append("nullable")
            if column_meta.get("fk"):
                attributes.append(f"fk={column_meta['fk']}")
            if column_meta.get("description"):
                attributes.append(f"description={column_meta['description']}")
            if column_meta.get("example"):
                attributes.append(f"example={column_meta['example']}")
            if column_meta.get("enum") is not None:
                attributes.append(f"enum={_format_enum(column_meta['enum'])}")
            table_lines.append(f"  - {column_name}: " + "; ".join(attributes))

        chunks.append("\n".join(table_lines))

    return "\n\n".join(chunks)

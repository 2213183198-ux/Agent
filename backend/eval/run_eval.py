from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from statistics import mean
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
RUNTIME_DEPS_DIR = ROOT_DIR / ".runtime_deps"

for path in (BACKEND_DIR, ROOT_DIR, RUNTIME_DEPS_DIR):
    path_str = str(path)
    if path.exists() and path_str not in sys.path:
        sys.path.insert(0, path_str)

from agent.graph import run_agent_graph
from config import get_settings


@dataclass
class EvalCase:
    case_id: str
    question: str
    expected_status: str
    expected_tables: list[str]
    expected_chart_type: str | None
    result_columns: list[str]
    ground_truth_sql: str | None = None
    expected_reject: bool = False


def serialize_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def normalize_row(row: dict[str, Any], columns: list[str]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for column in columns:
        normalized[column] = serialize_value(row.get(column))
    return normalized


def float_equal(left: float, right: float, tolerance: float = 1e-6) -> bool:
    return abs(left - right) <= tolerance


def value_equal(left: Any, right: Any) -> bool:
    if isinstance(left, float) and isinstance(right, float):
        return float_equal(left, right)
    return left == right


def rows_equal(actual: list[dict[str, Any]], expected: list[dict[str, Any]], columns: list[str]) -> bool:
    if len(actual) != len(expected):
        return False

    for actual_row, expected_row in zip(actual, expected, strict=False):
        for column in columns:
            if not value_equal(actual_row.get(column), expected_row.get(column)):
                return False
    return True


def load_cases(dataset_path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    with dataset_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            payload = json.loads(line)
            cases.append(
                EvalCase(
                    case_id=payload["id"],
                    question=payload["question"],
                    expected_status=payload.get("expected_status", "success"),
                    expected_tables=payload.get("expected_tables", []),
                    expected_chart_type=payload.get("expected_chart_type"),
                    result_columns=payload.get("result_columns", []),
                    ground_truth_sql=payload.get("ground_truth_sql"),
                    expected_reject=payload.get("expected_reject", False),
                )
            )
    return cases


async def fetch_rows(db: AsyncSession, sql: str) -> list[dict[str, Any]]:
    result = await db.execute(text(sql))
    rows = result.mappings().all()
    return [{key: serialize_value(value) for key, value in row.items()} for row in rows]


async def evaluate_case(
    db: AsyncSession,
    case: EvalCase,
    *,
    skip_chart_check: bool,
) -> dict[str, Any]:
    agent_result = await run_agent_graph(
        db=db,
        session_id=uuid4(),
        trace_id=uuid4(),
        question=case.question,
    )
    state = agent_result["state"]
    status_ok = state["status"] == case.expected_status

    if case.expected_reject:
        actual_projected: list[dict[str, Any]] = []
        expected_projected: list[dict[str, Any]] = []
        tables_ok = state["selected_tables"] == []
        chart_ok = state["chart_type"] is None and state["chart_json"] is None
        reject_ok = state["generated_sql"] is None and state["sql_result"] == []
        result_ok = reject_ok
        passed = status_ok and tables_ok and chart_ok and reject_ok
    else:
        expected_rows = await fetch_rows(db, case.ground_truth_sql or "")
        actual_projected = [normalize_row(row, case.result_columns) for row in state["sql_result"]]
        expected_projected = [normalize_row(row, case.result_columns) for row in expected_rows]

        tables_ok = set(case.expected_tables).issubset(set(state["selected_tables"]))
        chart_ok = (
            True
            if skip_chart_check or case.expected_chart_type is None
            else state["chart_type"] == case.expected_chart_type
        )
        columns_ok = all(
            column in row for row in state["sql_result"] for column in case.result_columns
        ) if state["sql_result"] else len(expected_rows) == 0
        result_ok = columns_ok and rows_equal(actual_projected, expected_projected, case.result_columns)
        reject_ok = False
        passed = status_ok and tables_ok and chart_ok and result_ok

    return {
        "id": case.case_id,
        "question": case.question,
        "passed": passed,
        "expected_reject": case.expected_reject,
        "reject_ok": reject_ok,
        "status_ok": status_ok,
        "tables_ok": tables_ok,
        "chart_ok": chart_ok,
        "result_ok": result_ok,
        "duration_ms": agent_result["duration_ms"],
        "llm_tokens": state["llm_tokens"],
        "actual_status": state["status"],
        "actual_tables": state["selected_tables"],
        "actual_chart_type": state["chart_type"],
        "actual_sql": state["generated_sql"],
        "error": state["error"],
        "expected_rows": expected_projected,
        "actual_rows": actual_projected,
    }


def summarize_results(dataset_name: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    status_hits = sum(1 for item in results if item["status_ok"])
    table_hits = sum(1 for item in results if item["tables_ok"])
    result_hits = sum(1 for item in results if item["result_ok"])
    chart_hits = sum(1 for item in results if item["chart_ok"])
    reject_cases = [item for item in results if item["expected_reject"]]
    reject_hits = sum(1 for item in reject_cases if item["reject_ok"])

    durations = [item["duration_ms"] for item in results]
    llm_tokens = [item["llm_tokens"] for item in results]

    return {
        "dataset": dataset_name,
        "total_cases": total,
        "passed_cases": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "status_accuracy": round(status_hits / total, 4) if total else 0.0,
        "table_hit_rate": round(table_hits / total, 4) if total else 0.0,
        "result_accuracy": round(result_hits / total, 4) if total else 0.0,
        "chart_hit_rate": round(chart_hits / total, 4) if total else 0.0,
        "reject_total": len(reject_cases),
        "reject_accuracy": round(reject_hits / len(reject_cases), 4) if reject_cases else None,
        "avg_duration_ms": round(mean(durations), 2) if durations else 0.0,
        "avg_llm_tokens": round(mean(llm_tokens), 2) if llm_tokens else 0.0,
    }


def print_case_result(result: dict[str, Any]) -> None:
    status = "PASS" if result["passed"] else "FAIL"
    print(
        f"[{status}] {result['id']} | duration={result['duration_ms']}ms | "
        f"status_ok={result['status_ok']} tables_ok={result['tables_ok']} "
        f"chart_ok={result['chart_ok']} result_ok={result['result_ok']} "
        f"reject_ok={result['reject_ok']}"
    )
    if not result["passed"]:
        print(f"  question: {result['question']}")
        print(f"  actual_status: {result['actual_status']} | error: {result['error']}")
        print(f"  actual_tables: {result['actual_tables']}")
        print(f"  actual_chart_type: {result['actual_chart_type']}")
        print(f"  actual_rows: {json.dumps(result['actual_rows'][:3], ensure_ascii=False)}")
        print(f"  expected_rows: {json.dumps(result['expected_rows'][:3], ensure_ascii=False)}")


async def run_dataset(
    dataset_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    skip_chart_check: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cases = load_cases(dataset_path)
    results: list[dict[str, Any]] = []

    async with session_factory() as db:
        for case in cases:
            result = await evaluate_case(db, case, skip_chart_check=skip_chart_check)
            results.append(result)
            print_case_result(result)

    summary = summarize_results(dataset_path.name, results)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary, results


async def async_main(args: argparse.Namespace) -> int:
    engine = create_async_engine(args.db_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    all_summaries: list[dict[str, Any]] = []
    all_results: dict[str, list[dict[str, Any]]] = {}
    try:
        for dataset in args.datasets:
            dataset_path = Path(dataset).resolve()
            summary, results = await run_dataset(
                dataset_path,
                session_factory,
                skip_chart_check=args.skip_chart_check,
            )
            all_summaries.append(summary)
            all_results[dataset_path.name] = results
    finally:
        await engine.dispose()

    if args.output:
        output_path = Path(args.output).resolve()
        payload = {"summaries": all_summaries, "results": all_results}
        output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote eval output to {output_path}")

    return 0


def parse_args() -> argparse.Namespace:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run batch evaluation for the analysis agent.")
    parser.add_argument(
        "--datasets",
        nargs="+",
        default=[
            str(Path(__file__).resolve().parent / "dev_set.jsonl"),
            str(Path(__file__).resolve().parent / "holdout_set.jsonl"),
        ],
        help="One or more dataset files in JSONL format.",
    )
    parser.add_argument(
        "--db-url",
        default=settings.db_url
        if "127.0.0.1" in settings.db_url or "localhost" in settings.db_url
        else "postgresql+asyncpg://dbuser:dbpass@127.0.0.1:5432/text2sql",
        help="Database URL used by the direct evaluation runner.",
    )
    parser.add_argument(
        "--skip-chart-check",
        action="store_true",
        help="Skip chart type validation. Useful when sandbox image is unavailable.",
    )
    parser.add_argument(
        "--output",
        help="Optional path to write JSON summary and per-case results.",
    )
    return parser.parse_args()


def main() -> int:
    return asyncio.run(async_main(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())

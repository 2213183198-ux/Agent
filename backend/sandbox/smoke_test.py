"""Smoke tests for sandbox execution and validators."""

from __future__ import annotations

import asyncio
import shutil
import subprocess

from .executor import SANDBOX_IMAGE, run_in_sandbox
from .validator import SQLValidationError, validate_python_safety, validate_sql


def test_sql_validator() -> None:
    validate_sql("SELECT * FROM biz.orders WHERE created_at > '2024-01-01'")
    validate_sql("WITH t AS (SELECT 1 AS a) SELECT * FROM t")
    print("[OK] SQL valid cases passed")

    invalid_cases = [
        "DROP TABLE biz.orders",
        "INSERT INTO biz.orders VALUES (1)",
        "SELECT 1; DROP TABLE biz.orders",
        "SELECT * INTO backup FROM biz.orders",
    ]
    for sql in invalid_cases:
        try:
            validate_sql(sql)
            print(f"[FAIL] SQL should have been rejected: {sql}")
        except SQLValidationError:
            print(f"[OK] SQL rejected: {sql[:50]}")


def test_python_validator() -> None:
    safe_code = """
import pandas as pd
_df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
"""
    assert validate_python_safety(safe_code) is None
    print("[OK] Safe Python code passed")

    dangerous_cases = [
        "import os\nos.system('rm -rf /')",
        "import subprocess\nsubprocess.run(['ls'])",
        "open('/etc/passwd').read()",
        "eval('1+1')",
    ]
    for code in dangerous_cases:
        result = validate_python_safety(code)
        if result:
            print(f"[OK] Dangerous code rejected: {result}")
        else:
            print(f"[FAIL] Dangerous code was not blocked: {code[:50]}")


async def test_sandbox_exec() -> None:
    code_ok = """
import pandas as pd
import plotly.express as px

_df = pd.DataFrame({
    "month": ["2024-01", "2024-02", "2024-03"],
    "revenue": [120000, 135000, 98000],
})
_fig = px.bar(_df, x="month", y="revenue", title="月度营收")
print("执行成功")
"""
    result = await run_in_sandbox(code_ok)
    assert result.status == "ok", f"Expected ok, got: {result.status} / {result.error}"
    assert result.result_json is not None, "Missing result_json"
    assert result.chart_json is not None, "Missing chart_json"
    print(f"[OK] Sandbox execution passed | duration={result.duration_ms}ms | rows={len(result.result_json)}")

    timeout_code = "import time\ntime.sleep(60)"
    timeout_result = await run_in_sandbox(timeout_code, timeout=5)
    assert timeout_result.status == "timeout", f"Expected timeout, got: {timeout_result.status}"
    print(f"[OK] Timeout handling passed | duration={timeout_result.duration_ms}ms")

    network_code = """
import urllib.request
urllib.request.urlopen("http://example.com", timeout=3)
"""
    network_result = await run_in_sandbox(network_code, timeout=10)
    assert network_result.status == "error", f"Expected network error, got: {network_result.status}"
    print("[OK] Network isolation passed")

    dangerous_code = "import os\nos.system('id')"
    rejected = await run_in_sandbox(dangerous_code)
    assert rejected.status == "rejected", f"Expected rejected, got: {rejected.status}"
    print("[OK] Dangerous code blocking passed")


def sandbox_runtime_ready() -> tuple[bool, str]:
    if shutil.which("docker") is None:
        return False, "docker CLI not found"

    inspect = subprocess.run(
        ["docker", "image", "inspect", SANDBOX_IMAGE],
        capture_output=True,
        text=True,
        check=False,
    )
    if inspect.returncode != 0:
        return False, f"sandbox image not found: {SANDBOX_IMAGE}"

    return True, ""


if __name__ == "__main__":
    print("\n-- SQL validation --")
    test_sql_validator()

    print("\n-- Python safety validation --")
    test_python_validator()

    ready, reason = sandbox_runtime_ready()
    if ready:
        print("\n-- Sandbox execution --")
        asyncio.run(test_sandbox_exec())
        print("\n[OK] All smoke tests passed, ready for B")
    else:
        print("\n-- Sandbox execution skipped --")
        print(f"[WARN] Container tests skipped: {reason}")

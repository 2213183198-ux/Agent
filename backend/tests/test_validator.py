from __future__ import annotations

import pytest

from sandbox.validator import SQLValidationError, validate_python_safety, validate_sql


def test_validate_sql_accepts_single_select() -> None:
    validate_sql("SELECT 1")


def test_validate_sql_rejects_non_readonly_statement() -> None:
    with pytest.raises(SQLValidationError):
        validate_sql("SELECT 1; DROP TABLE biz.orders")


def test_validate_python_safety_blocks_os_import() -> None:
    assert validate_python_safety("import os\nos.system('echo test')") == "禁止导入模块：os"


def test_validate_python_safety_allows_dataframe_code() -> None:
    code = """
import pandas as pd
_df = pd.DataFrame({"a": [1, 2]})
"""
    assert validate_python_safety(code) is None

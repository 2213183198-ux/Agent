"""沙箱流程使用的 SQL 与 Python 安全校验器。"""

from __future__ import annotations

import ast

import sqlglot
import sqlglot.expressions as exp


class SQLValidationError(Exception):
    """SQL 不安全或不被支持时抛出。"""


def validate_sql(sql: str, dialect: str = "postgres") -> None:
    sql = sql.strip()
    if not sql:
        raise SQLValidationError("SQL 不能为空")

    try:
        statements = sqlglot.parse(sql, dialect=dialect)
    except sqlglot.errors.ParseError as exc:
        raise SQLValidationError(f"SQL 解析失败：{exc}") from exc

    if not statements:
        raise SQLValidationError("没有解析出 SQL 语句")

    if len(statements) > 1:
        raise SQLValidationError("只允许一条 SQL 语句")

    stmt = statements[0]
    if not isinstance(stmt, exp.Select):
        raise SQLValidationError(
            f"只允许 SELECT / WITH...SELECT，实际收到：{type(stmt).__name__}"
        )

    if stmt.find(exp.Into):
        raise SQLValidationError("不允许使用 SELECT INTO")


def validate_python_safety(code: str) -> str | None:
    banned_calls = {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "breakpoint",
        "input",
    }
    banned_attrs = {"system", "popen"}
    banned_modules = {
        "os",
        "sys",
        "subprocess",
        "socket",
        "shutil",
        "pathlib",
        "importlib",
        "ctypes",
        "pickle",
        "multiprocessing",
        "threading",
    }

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"语法错误：{exc}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in banned_modules:
                    return f"禁止导入模块：{root}"
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in banned_modules:
                return f"禁止导入模块：{root}"
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in banned_calls:
                return f"禁止调用：{node.func.id}()"
            if isinstance(node.func, ast.Attribute) and node.func.attr in banned_attrs:
                return f"禁止调用属性：.{node.func.attr}()"

    return None

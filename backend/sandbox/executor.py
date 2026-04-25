"""Sandbox runner based on short-lived Docker containers."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any

from .validator import validate_python_safety

logger = logging.getLogger(__name__)

SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "text2sql_sandbox:latest")
DEFAULT_TIMEOUT = 30
MAX_CODE_LENGTH = 64 * 1024


@dataclass
class SandboxResult:
    status: str
    stdout: str = ""
    result_json: list[dict[str, Any]] | None = None
    chart_json: dict[str, Any] | None = None
    error: str | None = None
    duration_ms: int | None = None


async def run_in_sandbox(
    code: str,
    timeout: int = DEFAULT_TIMEOUT,
    image: str = SANDBOX_IMAGE,
    memory_limit: str = "256m",
    cpus: str = "0.5",
) -> SandboxResult:
    if len(code) > MAX_CODE_LENGTH:
        return SandboxResult(
            status="rejected",
            error=f"代码超过最大长度限制 {MAX_CODE_LENGTH} 字节",
        )

    rejection = validate_python_safety(code)
    if rejection:
        return SandboxResult(status="rejected", error=rejection)

    container_name = f"sandbox_{uuid.uuid4().hex[:12]}"
    started = time.monotonic()

    cmd = [
        "docker",
        "run",
        "--rm",
        "--name",
        container_name,
        "--network",
        "none",
        "--memory",
        memory_limit,
        "--memory-swap",
        memory_limit,
        "--cpus",
        cpus,
        "--pids-limit",
        "64",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges:true",
        "--tmpfs",
        "/tmp:size=32m,noexec,nosuid,nodev",
        "-i",
        image,
    ]

    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(input=code.encode("utf-8")),
            timeout=timeout,
        )
        duration_ms = int((time.monotonic() - started) * 1000)

        if proc.returncode != 0:
            return SandboxResult(
                status="error",
                error=stderr_bytes.decode(errors="replace"),
                duration_ms=duration_ms,
            )

        raw_stdout = stdout_bytes.decode(errors="replace").strip()
        last_line = raw_stdout.splitlines()[-1] if raw_stdout else "{}"
        payload = json.loads(last_line)
        return SandboxResult(
            status=payload.get("status", "error"),
            stdout=payload.get("stdout", ""),
            result_json=payload.get("result_json"),
            chart_json=payload.get("chart_json"),
            error=payload.get("error"),
            duration_ms=duration_ms,
        )
    except asyncio.TimeoutError:
        logger.warning("sandbox timeout: %s", container_name)
        await _remove_container(container_name)
        return SandboxResult(
            status="timeout",
            error=f"执行超时（>{timeout}s），容器已强制销毁",
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    except json.JSONDecodeError as exc:
        return SandboxResult(
            status="error",
            error=f"容器输出不是合法 JSON: {exc}",
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    except Exception as exc:
        logger.exception("sandbox execution failed")
        return SandboxResult(
            status="error",
            error=str(exc),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    finally:
        if proc and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass


async def _remove_container(container_name: str) -> None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "rm",
            "-f",
            container_name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=5)
    except Exception:
        logger.debug("failed to cleanup sandbox container %s", container_name, exc_info=True)

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from urllib import error, request


@dataclass
class LLMResponse:
    content: str
    total_tokens: int
    raw: dict


def _build_endpoint(base_url: str) -> str:
    trimmed = base_url.rstrip("/")
    if trimmed.endswith("/chat/completions"):
        return trimmed
    return f"{trimmed}/chat/completions"


def _chat_completion_sync(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    timeout_seconds: int,
    temperature: float,
    max_tokens: int | None,
) -> LLMResponse:
    payload: dict[str, object] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key}"

    req = request.Request(
        _build_endpoint(base_url),
        data=body,
        headers=headers,
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=timeout_seconds) as response:
            raw = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM HTTP 错误 {exc.code}: {details}") from exc
    except error.URLError as exc:
        raise RuntimeError(f"LLM 连接失败: {exc.reason}") from exc

    choices = raw.get("choices", [])
    if not choices:
        raise RuntimeError("LLM 未返回可用结果")

    message = choices[0].get("message", {})
    content = message.get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("LLM 返回内容为空")

    usage = raw.get("usage", {})
    total_tokens = int(
        usage.get(
            "total_tokens",
            (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0),
        )
        or 0
    )

    return LLMResponse(content=content, total_tokens=total_tokens, raw=raw)


async def chat_completion(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    timeout_seconds: int = 45,
    temperature: float = 0.0,
    max_tokens: int | None = None,
) -> LLMResponse:
    return await asyncio.to_thread(
        _chat_completion_sync,
        base_url=base_url,
        api_key=api_key,
        model=model,
        messages=messages,
        timeout_seconds=timeout_seconds,
        temperature=temperature,
        max_tokens=max_tokens,
    )

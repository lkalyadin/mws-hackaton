"""Клиент OpenCode Go: System One (decision) и Chat Completions (tutor).

Маршруты и приоритет — config/model_routes.yaml. Каждый фактический вызов
(включая ошибки и резервные попытки) пишется в mts_training.llm_calls.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Awaitable, Callable

import httpx
import yaml

from .config import settings
from . import db

GO_CHAT_BASE = "https://opencode.ai/inference/go/openai/v1"
GO_DECISION_BASE = "https://opencode.ai/inference/go/systemone/v1"
FREE_CHAT_BASE = "https://opencode.ai/inference/openai/v1"

_client: httpx.AsyncClient | None = None
_routes: dict | None = None

ChunkCallback = Callable[[str], Awaitable[None]]


class LLMError(Exception):
    def __init__(self, code: str, message: str = "", partial: str = ""):
        super().__init__(message or code)
        self.code = code
        self.partial = partial


def http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0))
    return _client


async def close_http() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def routes_config(reload: bool = False) -> dict:
    global _routes
    if _routes is None or reload:
        _routes = yaml.safe_load(settings.routes_path.read_text())
    return _routes


def candidates(purpose: str) -> list[dict]:
    data = routes_config()
    return [r for r in data.get("routes", {}).get(purpose, []) if r.get("enabled", True)]


def _base_url(candidate: dict) -> str:
    provider = candidate.get("provider", "")
    api = candidate.get("api", "chat")
    if provider == "opencode-go":
        return GO_DECISION_BASE if api == "systemone" else GO_CHAT_BASE
    return FREE_CHAT_BASE


def _headers(candidate: dict, session: str | None) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if candidate.get("provider") == "opencode-go" and settings.go_key:
        headers["Authorization"] = f"Bearer {settings.go_key}"
    if candidate.get("api") == "chat" and session:
        headers["x-opencode-session"] = session
    return headers


async def _log_call(
    *,
    purpose: str,
    try_no: int,
    candidate: dict,
    outcome: str,
    error_code: str | None,
    latency_ms: int,
    usage: dict | None,
    attempt_id: int | None,
    message_id: int | None,
) -> None:
    usage = usage or {}
    cached = 0
    details = usage.get("prompt_tokens_details") or {}
    if isinstance(details, dict):
        cached = int(details.get("cached_tokens") or 0)
    input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    try:
        await db.execute(
            """insert into mts_training.llm_calls
               (attempt_id, message_id, purpose, route_try, provider_key, model_id,
                outcome, error_code, latency_ms, input_tokens, cached_tokens, output_tokens)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                attempt_id,
                message_id,
                purpose,
                try_no,
                candidate.get("provider", "?"),
                candidate.get("model", "?"),
                outcome,
                error_code,
                latency_ms,
                input_tokens,
                cached,
                output_tokens,
            ),
        )
    except Exception:  # лог не должен ронять обработку
        pass


async def systemone(
    purpose: str,
    state: str,
    questions: dict,
    *,
    attempt_id: int | None = None,
    message_id: int | None = None,
    session: str | None = None,
) -> tuple[dict, str]:
    """Typed decision-вызов. Возвращает (answers, model_id)."""
    last_error = LLMError("decision_unavailable", "all decision candidates failed")
    for try_no, candidate in enumerate(candidates(purpose), start=1):
        if candidate.get("api") != "systemone":
            continue
        url = _base_url(candidate) + "/systemone"
        body = {"model": candidate["model"], "state": state, "questions": questions}
        started = time.monotonic()
        try:
            response = await http().post(
                url,
                headers=_headers(candidate, session),
                json=body,
                timeout=candidate.get("timeout", 30),
            )
            latency = int((time.monotonic() - started) * 1000)
            if response.status_code >= 400:
                await _log_call(
                    purpose=purpose, try_no=try_no, candidate=candidate,
                    outcome="error", error_code=f"http_{response.status_code}",
                    latency_ms=latency, usage=None,
                    attempt_id=attempt_id, message_id=message_id,
                )
                last_error = LLMError(f"http_{response.status_code}", response.text[:300])
                continue
            payload = response.json()
            answers = payload.get("answers")
            if not isinstance(answers, dict) or not answers:
                await _log_call(
                    purpose=purpose, try_no=try_no, candidate=candidate,
                    outcome="invalid_response", error_code="no_answers",
                    latency_ms=latency, usage=payload.get("usage"),
                    attempt_id=attempt_id, message_id=message_id,
                )
                last_error = LLMError("invalid_response", "no answers in response")
                continue
            await _log_call(
                purpose=purpose, try_no=try_no, candidate=candidate,
                outcome="ok", error_code=None, latency_ms=latency,
                usage=payload.get("usage"), attempt_id=attempt_id, message_id=message_id,
            )
            return answers, candidate["model"]
        except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
            latency = int((time.monotonic() - started) * 1000)
            await _log_call(
                purpose=purpose, try_no=try_no, candidate=candidate,
                outcome="timeout" if isinstance(exc, httpx.TimeoutException) else "error",
                error_code=type(exc).__name__, latency_ms=latency, usage=None,
                attempt_id=attempt_id, message_id=message_id,
            )
            last_error = LLMError(type(exc).__name__, str(exc)[:300])
    raise last_error


async def chat(
    purpose: str,
    messages: list[dict],
    *,
    attempt_id: int | None = None,
    message_id: int | None = None,
    session: str | None = None,
    max_tokens: int = 1500,
    temperature: float = 0.3,
    on_chunk: ChunkCallback | None = None,
) -> tuple[str, str]:
    """Chat-вызов с резервной цепочкой. Возвращает (text, model_id)."""
    last_error = LLMError("tutor_unavailable", "all tutor candidates failed")
    for try_no, candidate in enumerate(candidates(purpose), start=1):
        if candidate.get("api") != "chat":
            continue
        url = _base_url(candidate) + "/chat/completions"
        body = {
            "model": candidate["model"],
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        started = time.monotonic()
        if on_chunk is not None:
            body["stream"] = True
        try:
            if on_chunk is None:
                response = await http().post(
                    url,
                    headers=_headers(candidate, session),
                    json=body,
                    timeout=candidate.get("timeout", 120),
                )
                latency = int((time.monotonic() - started) * 1000)
                if response.status_code >= 400:
                    await _log_call(
                        purpose=purpose, try_no=try_no, candidate=candidate,
                        outcome="error", error_code=f"http_{response.status_code}",
                        latency_ms=latency, usage=None,
                        attempt_id=attempt_id, message_id=message_id,
                    )
                    last_error = LLMError(f"http_{response.status_code}", response.text[:300])
                    continue
                payload = response.json()
                try:
                    text = payload["choices"][0]["message"].get("content") or ""
                except (KeyError, IndexError, TypeError):
                    text = ""
                if not text.strip():
                    await _log_call(
                        purpose=purpose, try_no=try_no, candidate=candidate,
                        outcome="invalid_response", error_code="empty_content",
                        latency_ms=latency, usage=payload.get("usage"),
                        attempt_id=attempt_id, message_id=message_id,
                    )
                    last_error = LLMError("empty_content")
                    continue
                await _log_call(
                    purpose=purpose, try_no=try_no, candidate=candidate,
                    outcome="ok", error_code=None, latency_ms=latency,
                    usage=payload.get("usage"), attempt_id=attempt_id, message_id=message_id,
                )
                return text.strip(), candidate["model"]

            # streaming
            chunks: list[str] = []
            usage: dict | None = None
            async with http().stream(
                "POST", url, headers=_headers(candidate, session), json=body,
                timeout=candidate.get("timeout", 120),
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    latency = int((time.monotonic() - started) * 1000)
                    await _log_call(
                        purpose=purpose, try_no=try_no, candidate=candidate,
                        outcome="error", error_code=f"http_{response.status_code}",
                        latency_ms=latency, usage=None,
                        attempt_id=attempt_id, message_id=message_id,
                    )
                    last_error = LLMError(f"http_{response.status_code}")
                    continue
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if event.get("usage"):
                        usage = event["usage"]
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        chunks.append(piece)
                        await on_chunk(piece)
            latency = int((time.monotonic() - started) * 1000)
            text = "".join(chunks).strip()
            if not text:
                await _log_call(
                    purpose=purpose, try_no=try_no, candidate=candidate,
                    outcome="invalid_response", error_code="empty_content",
                    latency_ms=latency, usage=usage,
                    attempt_id=attempt_id, message_id=message_id,
                )
                last_error = LLMError("empty_content")
                continue
            await _log_call(
                purpose=purpose, try_no=try_no, candidate=candidate,
                outcome="ok", error_code=None, latency_ms=latency,
                usage=usage, attempt_id=attempt_id, message_id=message_id,
            )
            return text, candidate["model"]
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            latency = int((time.monotonic() - started) * 1000)
            await _log_call(
                purpose=purpose, try_no=try_no, candidate=candidate,
                outcome="timeout" if isinstance(exc, httpx.TimeoutException) else "error",
                error_code=type(exc).__name__, latency_ms=latency, usage=None,
                attempt_id=attempt_id, message_id=message_id,
            )
            partial = "".join(chunks) if on_chunk is not None else ""
            if partial:
                raise LLMError("stream_interrupted", str(exc)[:200], partial=partial)
            last_error = LLMError(type(exc).__name__, str(exc)[:200])
    raise last_error


def extract_json(text: str) -> dict:
    """Достать JSON-объект из ответа модели."""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        value = json.loads(cleaned)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            value = json.loads(match.group(0))
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    raise ValueError("no JSON object in model answer")


_usage_cache: tuple[float, dict | None] = (0.0, None)


async def usage(force: bool = False) -> dict | None:
    """Квоты Go (rolling/weekly/monthly), кэш 120 секунд."""
    global _usage_cache
    stamp, cached = _usage_cache
    if not force and cached is not None and time.time() - stamp < 120:
        return cached
    if not settings.go_key:
        return None
    try:
        response = await http().get(
            "https://opencode.ai/inference/go/v1/usage",
            headers={"Authorization": f"Bearer {settings.go_key}"},
            timeout=20,
        )
        if response.status_code != 200:
            return cached
        data = response.json().get("usage")
        _usage_cache = (time.time(), data)
        return data
    except (httpx.HTTPError, ValueError):
        return cached

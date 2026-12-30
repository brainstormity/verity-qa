"""Minimal Anthropic Messages API client shared by the test suite and the dashboard.

No SDK dependency: one HTTP call with httpx, explicit timeouts, and a JSON helper that
tolerates fenced code blocks and chatty model output.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

import httpx

API_URL = "https://api.anthropic.com/v1/messages"


def ai_model() -> str:
    return os.environ.get("AI_MODEL") or "claude-sonnet-5-6"


def ai_enabled() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


class AiUnavailableError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("AI is not configured: set ANTHROPIC_API_KEY to enable AI features.")


@dataclass
class Image:
    base64: str
    media_type: str = "image/png"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Reply:
    text: str
    model: str
    usage: Usage = field(default_factory=Usage)


def claude(
    prompt: str,
    *,
    system: str | None = None,
    images: list[Image] | None = None,
    max_tokens: int = 1500,
    temperature: float | None = None,
    timeout_s: float = 90.0,
) -> Reply:
    """Sends one user message (text plus optional images) and returns the text reply."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise AiUnavailableError()
    content: list[dict] = [
        {"type": "image", "source": {"type": "base64", "media_type": img.media_type, "data": img.base64}}
        for img in images or []
    ]
    content.append({"type": "text", "text": prompt})
    body: dict = {"model": ai_model(), "max_tokens": max_tokens, "messages": [{"role": "user", "content": content}]}
    # Newer models reject sampling parameters, so temperature is only sent when a caller asks for it.
    if temperature is not None:
        body["temperature"] = temperature
    if system:
        body["system"] = system
    res = httpx.post(
        API_URL,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json=body,
        timeout=timeout_s,
    )
    try:
        data = res.json()
    except ValueError:
        data = {}
    if res.status_code >= 400:
        message = (data.get("error") or {}).get("message") or "request failed"
        raise RuntimeError(f"Anthropic API {res.status_code}: {message}")
    text = "".join(c.get("text", "") for c in data.get("content", []) if c.get("type") == "text")
    usage = data.get("usage") or {}
    return Reply(
        text=text,
        model=data.get("model") or ai_model(),
        usage=Usage(usage.get("input_tokens", 0), usage.get("output_tokens", 0)),
    )


def parse_json_loose(text: str):
    """Extracts the first JSON object or array from model text."""
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    candidate = fenced.group(1) if fenced else text
    match = re.search(r"[\[{]", candidate)
    if not match:
        raise ValueError("Model reply contained no JSON.")
    start = match.start()
    opener = candidate[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    i = start
    while i < len(candidate):
        ch = candidate[i]
        if in_string:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return json.loads(candidate[start : i + 1])
        i += 1
    raise ValueError("Model reply contained incomplete JSON.")


def claude_json(prompt: str, **kwargs) -> tuple[object, Reply]:
    """Like claude(), but asks for JSON and parses it. Returns (data, reply)."""
    reply = claude(f"{prompt}\n\nReply with JSON only, no prose.", **kwargs)
    return parse_json_loose(reply.text), reply

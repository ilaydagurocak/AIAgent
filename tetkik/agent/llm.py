"""LLM planner for any OpenAI-compatible chat-completions endpoint
(OpenAI, Azure OpenAI, Gemini's OpenAI endpoint, vLLM, Ollama ...)."""

from __future__ import annotations

import json

from .base import Step, ToolCall
from .prompts import NUDGE, SYSTEM, USER


class LLMPlanner:
    name = "llm"

    def __init__(self, model: str, client=None, base_url: str | None = None, api_key: str | None = None,
                 temperature: float = 0.0, max_tokens: int = 4000):
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=base_url, api_key=api_key or "not-needed", max_retries=3, timeout=120)
        self.client, self.model = client, model
        self.temperature, self.max_tokens = temperature, max_tokens
        self.messages: list[dict] = []
        self.tools: list[dict] = []

    def begin(self, alert_id: str, tools: list[dict]) -> None:
        self.tools = tools
        self.messages = [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": USER.format(alert_id=alert_id)}]

    def next(self) -> Step:
        resp = self.client.chat.completions.create(
            model=self.model, messages=self.messages, tools=self.tools, tool_choice="auto",
            temperature=self.temperature, max_tokens=self.max_tokens,
        )
        msg = resp.choices[0].message
        calls, raw_calls = [], []
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
                if not isinstance(args, dict):
                    raise ValueError("arguments must be an object")
            except (json.JSONDecodeError, ValueError):
                args = {"__invalid_json__": raw[:500]}
            calls.append(ToolCall(tc.id, tc.function.name, args))
            raw_calls.append({"id": tc.id, "type": "function",
                              "function": {"name": tc.function.name, "arguments": raw}})
        entry = {"role": "assistant", "content": msg.content or ""}
        if raw_calls:
            entry["tool_calls"] = raw_calls
        self.messages.append(entry)
        u = getattr(resp, "usage", None)
        usage = {"prompt_tokens": getattr(u, "prompt_tokens", 0) or 0,
                 "completion_tokens": getattr(u, "completion_tokens", 0) or 0}
        return Step(calls=calls, text=msg.content or "", usage=usage)

    def observe(self, call: ToolCall, result: dict) -> None:
        self.messages.append({"role": "tool", "tool_call_id": call.id,
                              "content": json.dumps(result, ensure_ascii=False, default=str)})

    def observe_text(self, text: str = NUDGE) -> None:
        self.messages.append({"role": "user", "content": text})

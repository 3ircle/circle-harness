import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from .sse_parser import ParsedDelta


_THINK_PHASES = {"think", "thinking", "reasoning", "reasoning_content"}
_IGNORE_PHASES = {
    "web_search",
    "search",
    "function",
    "function_call",
    "tool",
    "tool_call",
    "status",
    "title_gen",
    "citation",
    "citations",
}


class QwenSSEParser:
    """
    Stateful parser for Qwen Chat (`chat.qwen.ai`) web SSE completion streams.

    Supports:
    1. Qwen web v2 streaming payloads (`/api/v2/chat/completions`):
       - Initial session event: `{"response.created": {"chat_id": "...", "response_id": "..."}}`
       - Phase-tagged deltas: `{"choices": [{"delta": {"content": "...", "phase": "think"|"answer", "status": "typing"|"finished"}}]}`
    2. Standard OpenAI-compatible deltas:
       - `{"choices": [{"delta": {"reasoning_content": "...", "content": "..."}, "finish_reason": "stop"}]}`
    3. Inline `<think>...</think>` reasoning tags inside `delta.content`, even when split across chunks.
    """

    def __init__(self) -> None:
        self.accumulated_thinking: str = ""
        self.accumulated_content: str = ""
        self.model: str = "qwen"
        self.session_id: Optional[str] = None
        self.done: bool = False

        self._in_think_tag: bool = False
        self._tag_buffer: str = ""

    def reset(self) -> None:
        self.accumulated_thinking = ""
        self.accumulated_content = ""
        self.model = "qwen"
        self.session_id = None
        self.done = False
        self._in_think_tag = False
        self._tag_buffer = ""

    def _route_tagged_text(self, text: str) -> Tuple[str, str]:
        """Splits inline `<think>...</think>` tags cleanly across arbitrary chunk boundaries."""
        if not text:
            return "", ""

        buf = self._tag_buffer + text
        self._tag_buffer = ""
        think_parts: List[str] = []
        content_parts: List[str] = []

        while buf:
            if self._in_think_tag:
                close_idx = buf.find("</think>")
                if close_idx != -1:
                    chunk = buf[:close_idx]
                    if chunk:
                        think_parts.append(chunk)
                    buf = buf[close_idx + len("</think>") :]
                    self._in_think_tag = False
                    continue

                # Keep potential partial `</think>` prefix buffered
                partial_len = self._matching_suffix_prefix(buf, "</think>")
                if partial_len:
                    emit = buf[:-partial_len]
                    if emit:
                        think_parts.append(emit)
                    self._tag_buffer = buf[-partial_len:]
                else:
                    think_parts.append(buf)
                break
            else:
                open_idx = buf.find("<think>")
                if open_idx != -1:
                    chunk = buf[:open_idx]
                    if chunk:
                        content_parts.append(chunk)
                    buf = buf[open_idx + len("<think>") :]
                    self._in_think_tag = True
                    continue

                partial_len = self._matching_suffix_prefix(buf, "<think>")
                if partial_len:
                    emit = buf[:-partial_len]
                    if emit:
                        content_parts.append(emit)
                    self._tag_buffer = buf[-partial_len:]
                else:
                    content_parts.append(buf)
                break

        t_delta = "".join(think_parts)
        c_delta = "".join(content_parts)
        if t_delta:
            self.accumulated_thinking += t_delta
        if c_delta:
            self.accumulated_content += c_delta
        return t_delta, c_delta

    @staticmethod
    def _matching_suffix_prefix(text: str, tag: str) -> int:
        max_check = min(len(text), len(tag) - 1)
        for length in range(max_check, 0, -1):
            if text.endswith(tag[:length]):
                return length
        return 0

    def _flush_tag_buffer(self) -> Tuple[str, str]:
        if not self._tag_buffer:
            return "", ""
        leftover = self._tag_buffer
        self._tag_buffer = ""
        if self._in_think_tag:
            self.accumulated_thinking += leftover
            return leftover, ""
        self.accumulated_content += leftover
        return "", leftover

    def _process_obj(self, parsed: Dict[str, Any]) -> Tuple[str, str]:
        thinking_delta = ""
        content_delta = ""

        # Metadata extraction: top-level or `response.created`
        if isinstance(parsed.get("model"), str) and parsed["model"]:
            self.model = parsed["model"]

        resp_created = parsed.get("response.created")
        if isinstance(resp_created, dict):
            cid = resp_created.get("chat_id") or resp_created.get("session_id")
            if isinstance(cid, str) and cid:
                self.session_id = cid
            if isinstance(resp_created.get("model"), str) and resp_created["model"]:
                self.model = resp_created["model"]

        sid = parsed.get("chat_id") or parsed.get("session_id")
        if isinstance(sid, str) and sid:
            self.session_id = sid

        # Primary OpenAI/Qwen choices[].delta payload
        choices = parsed.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0] if isinstance(choices[0], dict) else {}
            delta = first.get("delta") if isinstance(first.get("delta"), dict) else {}

            phase = str(delta.get("phase") or "").strip().lower()
            delta_status = str(delta.get("status") or "").strip().lower()
            finish_reason = first.get("finish_reason")

            raw_reasoning = delta.get("reasoning_content")
            if isinstance(raw_reasoning, str) and raw_reasoning:
                self.accumulated_thinking += raw_reasoning
                thinking_delta += raw_reasoning

            # Qwen thinking_summary phase carries reasoning text under delta.extra.summary_title / summary_thought
            if phase == "thinking_summary" and isinstance(delta.get("extra"), dict):
                extra = delta["extra"]
                for key in ("summary_title", "summary_thought"):
                    block = extra.get(key)
                    if isinstance(block, dict) and isinstance(block.get("content"), list):
                        chunk_txt = "".join(str(x) for x in block["content"] if isinstance(x, str))
                        if chunk_txt:
                            prefix = "\n" if (self.accumulated_thinking and key == "summary_title") else ""
                            suffix = "\n" if key == "summary_title" else ""
                            piece = f"{prefix}{chunk_txt}{suffix}"
                            self.accumulated_thinking += piece
                            thinking_delta += piece

            raw_content = delta.get("content")
            if isinstance(raw_content, str) and raw_content:
                if phase in _THINK_PHASES or phase == "thinking_summary":
                    self.accumulated_thinking += raw_content
                    thinking_delta += raw_content
                elif phase in _IGNORE_PHASES:
                    pass
                else:
                    t_d, c_d = self._route_tagged_text(raw_content)
                    thinking_delta += t_d
                    content_delta += c_d

            if finish_reason in ("stop", "length", "content_filter"):
                self.done = True
            elif delta_status in ("finished", "done") and phase in ("", "answer", "response"):
                self.done = True

            if self.done:
                ft, fc = self._flush_tag_buffer()
                thinking_delta += ft
                content_delta += fc
            return thinking_delta, content_delta

        # Fallback simple payloads: {"content": "...", "phase": "..."}
        if isinstance(parsed.get("content"), str) and parsed["content"]:
            phase = str(parsed.get("phase") or "").strip().lower()
            if phase in _THINK_PHASES:
                self.accumulated_thinking += parsed["content"]
                thinking_delta += parsed["content"]
            elif phase not in _IGNORE_PHASES:
                t_d, c_d = self._route_tagged_text(parsed["content"])
                thinking_delta += t_d
                content_delta += c_d

        return thinking_delta, content_delta

    def feed(self, raw_data: str, event_name: str = "") -> ParsedDelta:
        event_lower = (event_name or "").strip().lower()
        if event_lower in ("close", "finish", "done"):
            self.done = True
            ft, fc = self._flush_tag_buffer()
            return ParsedDelta(
                thinking_delta=ft,
                content_delta=fc,
                done=True,
                model=self.model,
                session_id=self.session_id,
            )

        if raw_data is None:
            return ParsedDelta()

        data_str = raw_data.strip()
        if not data_str:
            return ParsedDelta()

        if data_str == "[DONE]":
            self.done = True
            ft, fc = self._flush_tag_buffer()
            return ParsedDelta(
                thinking_delta=ft,
                content_delta=fc,
                done=True,
                model=self.model,
                session_id=self.session_id,
            )

        try:
            parsed = json.loads(data_str)
        except json.JSONDecodeError:
            return ParsedDelta()

        if not isinstance(parsed, dict):
            return ParsedDelta()

        thinking_delta, content_delta = self._process_obj(parsed)
        return ParsedDelta(
            thinking_delta=thinking_delta,
            content_delta=content_delta,
            done=self.done,
            model=self.model,
            session_id=self.session_id,
        )

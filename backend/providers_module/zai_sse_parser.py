import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .sse_parser import ParsedDelta


_THINK_PHASES = {"think", "thinking", "reasoning", "reasoning_content"}
_ANSWER_PHASES = {"", "answer", "response", "content", "other"}
_IGNORE_PHASES = {
    "web_search",
    "search",
    "tool",
    "tool_call",
    "function",
    "function_call",
    "status",
    "title_gen",
    "citation",
    "citations",
}

_REASONING_DETAILS_RE = re.compile(
    r'<details[^>]*type=["\']reasoning["\'][^>]*>(.*?)</details>',
    re.IGNORECASE | re.DOTALL,
)
_SUMMARY_TAG_RE = re.compile(r"<summary[^>]*>.*?</summary>", re.IGNORECASE | re.DOTALL)


def _strip_reasoning_wrapper(text: str) -> str:
    """Removes Z.ai `<details type="reasoning"><summary>...</summary>...</details>` chrome."""
    if not text:
        return ""
    cleaned = _SUMMARY_TAG_RE.sub("", text)
    cleaned = re.sub(r"</?details[^>]*>", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


class ZaiSSEParser:
    """
    Stateful parser for Z.ai Chat (`chat.z.ai`) web SSE completion streams.

    Supports:
    1. Z.ai native web envelope:
       `{"type": "chat:completion", "data": {"phase": "thinking"|"answer"|"done", "delta_content": "...", "edit_content": "...", "edit_index": N}}`
    2. Standard OpenAI/GLM compatible deltas:
       `{"choices": [{"delta": {"reasoning_content": "...", "content": "..."}, "finish_reason": "stop"}]}`
    3. Inline `<think>...</think>` reasoning tags split across arbitrary chunk boundaries.
    """

    def __init__(self) -> None:
        self.accumulated_thinking: str = ""
        self.accumulated_content: str = ""
        self.model: str = "zai"
        self.session_id: Optional[str] = None
        self.done: bool = False

        self._in_think_tag: bool = False
        self._tag_buffer: str = ""
        self._current_phase: str = ""
        # Raw Z.ai combined stream buffer for `edit_index` / `edit_content` patching
        self._raw_stream_text: str = ""

    def reset(self) -> None:
        self.accumulated_thinking = ""
        self.accumulated_content = ""
        self.model = "zai"
        self.session_id = None
        self.done = False
        self._in_think_tag = False
        self._tag_buffer = ""
        self._current_phase = ""
        self._raw_stream_text = ""

    @staticmethod
    def _matching_suffix_prefix(text: str, tag: str) -> int:
        max_check = min(len(text), len(tag) - 1)
        for length in range(max_check, 0, -1):
            if text.endswith(tag[:length]):
                return length
        return 0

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

    def _extract_reasoning_details(self, text: str) -> Tuple[str, str]:
        """Splits `<details type="reasoning">...</details>` from final answer text."""
        if not text:
            return "", ""
        matches = list(_REASONING_DETAILS_RE.finditer(text))
        if not matches:
            return "", text
        think_chunks = [_strip_reasoning_wrapper(m.group(1)) for m in matches]
        thinking = "\n".join(c for c in think_chunks if c)
        answer = _REASONING_DETAILS_RE.sub("", text).strip()
        return thinking, answer

    def _apply_edit_patch(self, edit_content: str, edit_index: Optional[int], phase: str) -> Tuple[str, str]:
        """
        Applies Z.ai's `edit_content` (with optional `edit_index`) patch to the current
        phase buffer and returns incremental `(thinking_delta, content_delta)`.
        """
        if not isinstance(edit_content, str):
            return "", ""

        if phase in _THINK_PHASES:
            target = self.accumulated_thinking
            if isinstance(edit_index, int) and 0 <= edit_index <= len(target):
                updated = target[:edit_index] + edit_content
            else:
                updated = edit_content
            if updated.startswith(target):
                delta = updated[len(target) :]
            else:
                delta = updated if updated != target else ""
            self.accumulated_thinking = updated
            return delta, ""

        # If edit_content contains a `<details type="reasoning">` wrapper, split it cleanly
        if "<details" in edit_content.lower() and "reasoning" in edit_content.lower():
            extracted_think, extracted_answer = self._extract_reasoning_details(edit_content)
            t_delta = ""
            c_delta = ""
            if extracted_think and extracted_think != self.accumulated_thinking:
                if extracted_think.startswith(self.accumulated_thinking):
                    t_delta = extracted_think[len(self.accumulated_thinking) :]
                self.accumulated_thinking = extracted_think
            if extracted_answer and extracted_answer != self.accumulated_content:
                if extracted_answer.startswith(self.accumulated_content):
                    c_delta = extracted_answer[len(self.accumulated_content) :]
                self.accumulated_content = extracted_answer
            return t_delta, c_delta

        target = self.accumulated_content
        if isinstance(edit_index, int) and 0 <= edit_index <= len(target):
            updated = target[:edit_index] + edit_content
        else:
            # Handle `edit_index` relative to combined raw buffer when available
            if isinstance(edit_index, int) and 0 <= edit_index <= len(self._raw_stream_text):
                self._raw_stream_text = self._raw_stream_text[:edit_index] + edit_content
                return "", ""
            updated = edit_content

        if updated.startswith(target):
            delta = updated[len(target) :]
        else:
            delta = updated if updated != target else ""
        self.accumulated_content = updated
        return "", delta

    def _process_zai_data(self, data: Dict[str, Any]) -> Tuple[str, str]:
        thinking_delta = ""
        content_delta = ""

        model = data.get("model")
        if isinstance(model, str) and model:
            self.model = model

        cid = data.get("chat_id") or data.get("session_id")
        if isinstance(cid, str) and cid:
            self.session_id = cid

        raw_phase = data.get("phase")
        phase = str(raw_phase).strip().lower() if isinstance(raw_phase, str) else self._current_phase
        if phase:
            self._current_phase = phase

        if phase == "done" or data.get("done") is True:
            self.done = True
            ft, fc = self._flush_tag_buffer()
            thinking_delta += ft
            content_delta += fc
            return thinking_delta, content_delta

        if phase in _IGNORE_PHASES:
            return "", ""

        delta_content = data.get("delta_content")
        edit_content = data.get("edit_content")
        edit_index = data.get("edit_index")
        if not isinstance(edit_index, int):
            edit_index = None

        if isinstance(delta_content, str) and delta_content:
            self._raw_stream_text += delta_content
            if phase in _THINK_PHASES:
                self.accumulated_thinking += delta_content
                thinking_delta += delta_content
            else:
                t_d, c_d = self._route_tagged_text(delta_content)
                thinking_delta += t_d
                content_delta += c_d

        if isinstance(edit_content, str) and edit_content:
            t_d, c_d = self._apply_edit_patch(edit_content, edit_index, phase)
            thinking_delta += t_d
            content_delta += c_d

        # Fallback: non-delta `content` / `reasoning_content` inside `data`
        if not delta_content and not edit_content:
            raw_reasoning = data.get("reasoning_content")
            if isinstance(raw_reasoning, str) and raw_reasoning:
                self.accumulated_thinking += raw_reasoning
                thinking_delta += raw_reasoning

            raw_content = data.get("content")
            if isinstance(raw_content, str) and raw_content:
                if phase in _THINK_PHASES:
                    self.accumulated_thinking += raw_content
                    thinking_delta += raw_content
                elif phase in _ANSWER_PHASES:
                    if "<details" in raw_content.lower() and "reasoning" in raw_content.lower():
                        extracted_think, extracted_answer = self._extract_reasoning_details(raw_content)
                        if extracted_think:
                            self.accumulated_thinking += extracted_think
                            thinking_delta += extracted_think
                        if extracted_answer:
                            self.accumulated_content += extracted_answer
                            content_delta += extracted_answer
                    else:
                        t_d, c_d = self._route_tagged_text(raw_content)
                        thinking_delta += t_d
                        content_delta += c_d

        return thinking_delta, content_delta

    def _process_obj(self, parsed: Dict[str, Any]) -> Tuple[str, str]:
        thinking_delta = ""
        content_delta = ""

        # Top-level metadata
        if isinstance(parsed.get("model"), str) and parsed["model"]:
            self.model = parsed["model"]
        sid = parsed.get("chat_id") or parsed.get("session_id")
        if isinstance(sid, str) and sid:
            self.session_id = sid

        # 1. Z.ai native envelope: `{"type": "chat:completion", "data": {...}}`
        event_type = str(parsed.get("type") or "").strip().lower()
        nested_data = parsed.get("data")
        if isinstance(nested_data, dict) and (
            event_type in ("chat:completion", "completion", "chat:message", "")
            and any(
                k in nested_data
                for k in ("phase", "delta_content", "edit_content", "reasoning_content", "done")
            )
        ):
            return self._process_zai_data(nested_data)

        # 2. Direct OpenAI/GLM `choices[].delta` payload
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

            raw_content = delta.get("content")
            if isinstance(raw_content, str) and raw_content:
                if phase in _THINK_PHASES:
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
            elif delta_status in ("finished", "done") and phase in _ANSWER_PHASES:
                self.done = True

            if self.done:
                ft, fc = self._flush_tag_buffer()
                thinking_delta += ft
                content_delta += fc
            return thinking_delta, content_delta

        # 3. Direct flat payload: `{"phase": "...", "delta_content": "..."}`
        if any(k in parsed for k in ("phase", "delta_content", "edit_content", "reasoning_content")):
            return self._process_zai_data(parsed)

        if isinstance(parsed.get("content"), str) and parsed["content"]:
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

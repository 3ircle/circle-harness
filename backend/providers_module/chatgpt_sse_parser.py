import json
from typing import Any, Dict, List, Optional, Tuple

from .sse_parser import ParsedDelta


class ChatGPTSSEParser:
    """
    Stateful parser for ChatGPT web (`chatgpt.com`) SSE completion streams.

    Supports both:
    1. Modern `v1` JSON-patch delta protocol (`/backend-api/f/conversation`):
       - Initial message object: `{"v": {"conversation_id": "...", "message": {"author": {"role": "assistant"}, ...}}}`
       - Explicit path patch: `{"p": "/message/content/parts/0", "o": "append", "v": "token"}`
       - Batched patches: `{"o": "patch", "v": [{"p": "...", "o": "...", "v": "..."}, ...]}`
       - Shorthand token carry-forward: `{"v": "token"}`
       - Thoughts / reasoning paths (`/message/content/thoughts/...` or `content_type == "thoughts"`)
    2. Classic snapshot protocol (`/backend-api/conversation`):
       - `{"conversation_id": "...", "message": {"author": {"role": "assistant"}, "content": {"parts": ["cumulative text"]}, "status": "in_progress"|"finished_successfully"}}`
    3. Standard OpenAI-style `choices[].delta` fallback if ever emitted.
    """

    def __init__(self) -> None:
        self.accumulated_thinking: str = ""
        self.accumulated_content: str = ""
        self.model: str = "chatgpt"
        self.session_id: Optional[str] = None
        self.done: bool = False

        # Active message state for v1 patch streams
        self._current_role: str = "assistant"
        self._current_content_type: str = "text"
        self._current_recipient: str = "all"
        self._active_target: str = "RESPONSE"  # "RESPONSE" | "THINK" | "IGNORE"
        self._current_path: str = ""
        self._last_snapshot_text: str = ""

    def reset(self) -> None:
        self.accumulated_thinking = ""
        self.accumulated_content = ""
        self.model = "chatgpt"
        self.session_id = None
        self.done = False
        self._current_role = "assistant"
        self._current_content_type = "text"
        self._current_recipient = "all"
        self._active_target = "RESPONSE"
        self._current_path = ""
        self._last_snapshot_text = ""

    def _is_visible_assistant_message(self) -> bool:
        if self._current_role != "assistant":
            return False
        if self._current_recipient and self._current_recipient != "all":
            return False
        return True

    def _classify_path(self, path: str) -> Optional[str]:
        if not path:
            return self._active_target
        lower = path.strip().lower()
        if "/message/content/thoughts" in lower or "reasoning" in lower:
            return "THINK" if self._current_role == "assistant" else "IGNORE"
        if "/message/content/parts" in lower:
            if not self._is_visible_assistant_message():
                return "IGNORE"
            if self._current_content_type in ("thoughts", "reasoning_recap"):
                return "THINK"
            if self._current_content_type in ("text", "multimodal_text", ""):
                return "RESPONSE"
            return "IGNORE"
        if "/message/content/text" in lower:
            if not self._is_visible_assistant_message():
                return "IGNORE"
            return "RESPONSE"
        return None

    def _route_text(self, target: str, text: str) -> Tuple[str, str]:
        if not text or target == "IGNORE":
            return "", ""
        if target == "THINK":
            self.accumulated_thinking += text
            return text, ""
        self.accumulated_content += text
        return "", text

    def _ingest_message_object(self, msg: Dict[str, Any], *, is_snapshot: bool = False) -> Tuple[str, str]:
        thinking_delta = ""
        content_delta = ""

        author = msg.get("author")
        if isinstance(author, dict) and isinstance(author.get("role"), str):
            self._current_role = author["role"].strip().lower()

        recipient = msg.get("recipient")
        if isinstance(recipient, str):
            self._current_recipient = recipient.strip().lower()
        else:
            self._current_recipient = "all"

        metadata = msg.get("metadata")
        if isinstance(metadata, dict):
            slug = metadata.get("model_slug") or metadata.get("default_model_slug") or metadata.get("model")
            if isinstance(slug, str) and slug:
                self.model = slug

        content = msg.get("content")
        if isinstance(content, dict):
            ctype = str(content.get("content_type") or "text").strip().lower()
            self._current_content_type = ctype

            if not self._is_visible_assistant_message():
                self._active_target = "IGNORE"
            elif ctype in ("thoughts", "reasoning_recap"):
                self._active_target = "THINK"
                thoughts_list = content.get("thoughts")
                if isinstance(thoughts_list, list):
                    for item in thoughts_list:
                        if isinstance(item, dict):
                            t_text = str(item.get("content") or item.get("summary") or "")
                            if t_text:
                                t_d, _ = self._route_text("THINK", t_text)
                                thinking_delta += t_d
                parts = content.get("parts")
                if isinstance(parts, list):
                    joined = "".join(p for p in parts if isinstance(p, str))
                    if joined:
                        t_d, _ = self._route_text("THINK", joined)
                        thinking_delta += t_d
            elif ctype in ("text", "multimodal_text", ""):
                self._active_target = "RESPONSE"
                parts = content.get("parts")
                if isinstance(parts, list):
                    joined = "".join(p for p in parts if isinstance(p, str))
                    if joined:
                        if is_snapshot:
                            if joined.startswith(self._last_snapshot_text):
                                diff = joined[len(self._last_snapshot_text) :]
                            elif joined != self._last_snapshot_text:
                                diff = joined
                            else:
                                diff = ""
                            self._last_snapshot_text = joined
                            if diff:
                                _, c_d = self._route_text("RESPONSE", diff)
                                content_delta += c_d
                        else:
                            _, c_d = self._route_text("RESPONSE", joined)
                            content_delta += c_d
            else:
                self._active_target = "IGNORE"

        status_val = str(msg.get("status") or "").strip().lower()
        if (
            status_val in ("finished_successfully", "finished")
            and self._is_visible_assistant_message()
            and self._current_content_type in ("text", "multimodal_text", "")
            and (self.accumulated_content or content_delta)
        ):
            self.done = True

        return thinking_delta, content_delta

    def _process_patch_op(self, op: Dict[str, Any]) -> Tuple[str, str]:
        thinking_delta = ""
        content_delta = ""

        p = op.get("p")
        has_p = isinstance(p, str) and bool(p.strip())
        o = str(op.get("o") or "").strip().lower()
        v = op.get("v")

        if has_p:
            self._current_path = p.strip()
            classified = self._classify_path(self._current_path)
            if classified is not None:
                self._active_target = classified

        # Nested patch array: {"o": "patch", "v": [{p, o, v}, ...]}
        if o == "patch" and isinstance(v, list):
            for sub in v:
                if isinstance(sub, dict):
                    t_d, c_d = self._process_patch_op(sub)
                    thinking_delta += t_d
                    content_delta += c_d
            return thinking_delta, content_delta

        # Status updates
        if has_p and self._current_path.lower().endswith("/status") and isinstance(v, str):
            if (
                v.strip().lower() in ("finished_successfully", "finished")
                and self._is_visible_assistant_message()
                and self._current_content_type in ("text", "multimodal_text", "")
                and self.accumulated_content
            ):
                self.done = True
            return thinking_delta, content_delta

        # Metadata model slug updates
        if has_p and "model_slug" in self._current_path.lower() and isinstance(v, str) and v:
            self.model = v
            return thinking_delta, content_delta

        # Message object initialization: {"v": {"conversation_id": "...", "message": {...}}}
        if isinstance(v, dict):
            cid = v.get("conversation_id") or v.get("session_id")
            if isinstance(cid, str) and cid:
                self.session_id = cid
            if isinstance(v.get("message"), dict):
                t_d, c_d = self._ingest_message_object(v["message"], is_snapshot=False)
                thinking_delta += t_d
                content_delta += c_d
            elif has_p and "/thoughts" in self._current_path.lower():
                t_text = str(v.get("content") or v.get("summary") or "")
                if t_text:
                    t_d, _ = self._route_text("THINK", t_text)
                    thinking_delta += t_d
            return thinking_delta, content_delta

        # Thought list add/replace
        if isinstance(v, list) and has_p and "/thoughts" in self._current_path.lower():
            for item in v:
                if isinstance(item, dict):
                    t_text = str(item.get("content") or item.get("summary") or "")
                    if t_text:
                        t_d, _ = self._route_text("THINK", t_text)
                        thinking_delta += t_d
            return thinking_delta, content_delta

        # String token delta (either explicit path or shorthand {"v": "token"})
        if isinstance(v, str):
            if has_p:
                target = self._classify_path(self._current_path)
            else:
                target = self._active_target
            if target:
                t_d, c_d = self._route_text(target, v)
                thinking_delta += t_d
                content_delta += c_d
            return thinking_delta, content_delta

        return thinking_delta, content_delta

    def _process_obj(self, parsed: Dict[str, Any]) -> Tuple[str, str]:
        thinking_delta = ""
        content_delta = ""

        # Top-level metadata
        cid = parsed.get("conversation_id") or parsed.get("session_id")
        if isinstance(cid, str) and cid:
            self.session_id = cid
        if isinstance(parsed.get("model"), str) and parsed["model"]:
            self.model = parsed["model"]

        ev_type = str(parsed.get("type") or "").strip().lower()
        if ev_type in ("message_stream_complete", "conversation_stream_complete"):
            self.done = True
            return thinking_delta, content_delta

        # Format 1: OpenAI-style choices[].delta fallback
        choices = parsed.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0] if isinstance(choices[0], dict) else {}
            delta = first.get("delta") if isinstance(first.get("delta"), dict) else {}
            if isinstance(delta.get("reasoning_content"), str) and delta["reasoning_content"]:
                t_d, _ = self._route_text("THINK", delta["reasoning_content"])
                thinking_delta += t_d
            if isinstance(delta.get("content"), str) and delta["content"]:
                _, c_d = self._route_text("RESPONSE", delta["content"])
                content_delta += c_d
            if first.get("finish_reason") in ("stop", "length", "content_filter"):
                self.done = True
            return thinking_delta, content_delta

        # Format 2: v1 delta patch payload (`v`, `p`, `o`)
        if "v" in parsed or "o" in parsed or "p" in parsed:
            return self._process_patch_op(parsed)

        # Format 3: Classic ChatGPT full-message snapshot
        if isinstance(parsed.get("message"), dict):
            return self._ingest_message_object(parsed["message"], is_snapshot=True)

        return thinking_delta, content_delta

    def feed(self, raw_data: str, event_name: str = "") -> ParsedDelta:
        event_lower = (event_name or "").strip().lower()
        if event_lower in ("close", "finish", "done"):
            self.done = True
            return ParsedDelta(done=True, model=self.model, session_id=self.session_id)

        if raw_data is None:
            return ParsedDelta()

        data_str = raw_data.strip()
        if not data_str:
            return ParsedDelta()

        if data_str == "[DONE]":
            self.done = True
            return ParsedDelta(done=True, model=self.model, session_id=self.session_id)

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

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class ParsedDelta:
    """Normalized incremental update extracted from a single SSE payload."""
    thinking_delta: str = ""
    content_delta: str = ""
    done: bool = False
    model: Optional[str] = None
    session_id: Optional[str] = None


class DeepSeekSSEParser:
    """
    Stateful parser for DeepSeek web SSE completion streams.

    Supports both:
    1. OpenAI-compatible SSE chunks:
       {"choices": [{"delta": {"content": "...", "reasoning_content": "..."}}], "model": "..."}
    2. DeepSeek web v0 JSON-patch / fragment streams (p / o / v protocol with state carry-forward):
       - {"v": {"response": {"fragments": [{"type": "THINK"|"RESPONSE", "content": "..."}]}}}
       - {"p": "response/fragments", "o": "APPEND", "v": [{"type": "THINK"|"RESPONSE", "content": "..."}]}
       - {"p": "response/fragments/-1/content", "o": "APPEND", "v": "token"}
       - {"p": "response/fragments/0/content", "o": "APPEND", "v": "token"}
       - {"v": "token"}  (inherits active text target from previous frames)
       - {"p": "response", "o": "BATCH", "v": [{"p": "fragments", "o": "APPEND", "v": [...]}]}
       - {"p": "response/status", "v": "FINISHED"}
    """

    def __init__(self) -> None:
        self.accumulated_thinking: str = ""
        self.accumulated_content: str = ""
        self.model: str = "deepseek-chat"
        self.session_id: Optional[str] = None
        self.done: bool = False

        # Ordered list of fragment kinds ('THINK' or 'RESPONSE') and id -> kind lookup
        self._fragment_order: List[str] = []
        self._fragment_by_id: Dict[int, str] = {}
        # Active target kind for shorthand {"v": "token"} frames
        self._active_text_kind: str = "RESPONSE"
        self._current_path: str = ""

    def reset(self) -> None:
        self.accumulated_thinking = ""
        self.accumulated_content = ""
        self.model = "deepseek-chat"
        self.session_id = None
        self.done = False
        self._fragment_order.clear()
        self._fragment_by_id.clear()
        self._active_text_kind = "RESPONSE"
        self._current_path = ""

    def _classify_fragment_type(self, raw_type: str) -> str:
        t = (raw_type or "").strip().upper()
        if t in ("THINK", "THINKING", "REASONING", "REASONING_CONTENT"):
            return "THINK"
        if t in ("SEARCH", "WEB_SEARCH", "TOOL", "STATUS"):
            return "IGNORE"
        return "RESPONSE"

    def _route_text(self, target_kind: str, text: str) -> Tuple[str, str]:
        if not text or target_kind == "IGNORE":
            return "", ""
        if target_kind == "THINK":
            self.accumulated_thinking += text
            return text, ""
        self.accumulated_content += text
        return "", text

    def _handle_fragments_list(self, fragments: List[dict]) -> Tuple[str, str]:
        think_parts: List[str] = []
        content_parts: List[str] = []

        for frag in fragments:
            if not isinstance(frag, dict):
                continue

            kind = self._classify_fragment_type(frag.get("type", "RESPONSE"))
            self._fragment_order.append(kind)
            frag_id = frag.get("id")
            if isinstance(frag_id, int):
                self._fragment_by_id[frag_id] = kind

            if kind in ("THINK", "RESPONSE"):
                self._active_text_kind = kind
                self._current_path = "response/fragments/-1/content"

            text = frag.get("content")
            if isinstance(text, str) and text:
                t_delta, c_delta = self._route_text(kind, text)
                if t_delta:
                    think_parts.append(t_delta)
                if c_delta:
                    content_parts.append(c_delta)

        return "".join(think_parts), "".join(content_parts)

    def _resolve_fragment_index_kind(self, idx_str: str) -> str:
        try:
            idx = int(idx_str)
        except ValueError:
            return self._active_text_kind

        if idx < 0:
            if self._fragment_order:
                try:
                    return self._fragment_order[idx]
                except IndexError:
                    return self._fragment_order[-1]
            return self._active_text_kind

        if idx in self._fragment_by_id:
            return self._fragment_by_id[idx]
        if 0 <= idx < len(self._fragment_order):
            return self._fragment_order[idx]
        return self._active_text_kind

    def _kind_for_path(self, path: str) -> Optional[str]:
        if not path:
            return self._active_text_kind
        lower = path.strip("/").lower()

        if "thinking_content" in lower or "reasoning_content" in lower:
            return "THINK"
        if lower in ("content", "response/content") or lower.endswith("/response/content"):
            return "RESPONSE"
        if "fragments/" in lower and lower.endswith("/content"):
            parts = lower.split("/")
            if len(parts) >= 3:
                return self._resolve_fragment_index_kind(parts[-2])
            return self._active_text_kind
        return None

    def _join_path(self, parent: str, child: Optional[str]) -> str:
        if not child:
            return parent
        if not parent or child.startswith("response/"):
            return child.strip("/")
        return f"{parent.strip('/')}/{child.strip('/')}"

    def _process_obj(self, parsed: Dict[str, Any], parent_path: str = "") -> Tuple[str, str]:
        thinking_delta = ""
        content_delta = ""

        # Metadata extraction
        if isinstance(parsed.get("model"), str) and parsed["model"]:
            self.model = parsed["model"]
        sid = parsed.get("session_id") or parsed.get("chat_id") or parsed.get("chat_session_id")
        if isinstance(sid, str) and sid:
            self.session_id = sid

        # --- Format 1: OpenAI-style choices[].delta ---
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

        # --- Format 2: DeepSeek JSON-patch / fragment protocol ---
        raw_p = parsed.get("p")
        has_explicit_p = isinstance(raw_p, str) and bool(raw_p.strip())
        effective_path = self._join_path(parent_path, raw_p) if has_explicit_p else (parent_path or self._current_path)
        o = (parsed.get("o") or "").upper()
        v = parsed.get("v")

        # Update active text kind ONLY when path points to a real content/fragment field
        if has_explicit_p:
            path_kind = self._kind_for_path(effective_path)
            if path_kind in ("THINK", "RESPONSE"):
                self._active_text_kind = path_kind
                self._current_path = effective_path
            elif "fragments" in effective_path.lower():
                self._current_path = effective_path

        # BATCH operations: {"p": "response", "o": "BATCH", "v": [{"p": ..., "o": ..., "v": ...}, ...]}
        if o == "BATCH" and isinstance(v, list):
            batch_parent = effective_path if has_explicit_p else parent_path
            for op in v:
                if not isinstance(op, dict):
                    continue
                t_d, c_d = self._process_obj(op, parent_path=batch_parent)
                thinking_delta += t_d
                content_delta += c_d
            return thinking_delta, content_delta

        # Status finished check
        if effective_path.lower().endswith("status") and isinstance(v, str):
            if v.upper() in ("FINISHED", "DONE", "COMPLETED"):
                self.done = True
            return thinking_delta, content_delta

        # Fragment type change: {"p": "response/fragments/-1/type", "v": "THINK"|"RESPONSE"}
        if effective_path.lower().endswith("/type") and "fragments" in effective_path.lower() and isinstance(v, str):
            kind = self._classify_fragment_type(v)
            if kind in ("THINK", "RESPONSE"):
                self._active_text_kind = kind
                if self._fragment_order:
                    self._fragment_order[-1] = kind
            return thinking_delta, content_delta

        # Root response initialization: {"v": {"response": {"fragments": [...], ...}}}
        if isinstance(v, dict):
            resp = v.get("response") if isinstance(v.get("response"), dict) else v
            if isinstance(resp, dict):
                if isinstance(resp.get("chat_session_id"), str) and resp["chat_session_id"]:
                    self.session_id = resp["chat_session_id"]
                if isinstance(resp.get("fragments"), list):
                    t_d, c_d = self._handle_fragments_list(resp["fragments"])
                    thinking_delta += t_d
                    content_delta += c_d
                else:
                    if isinstance(resp.get("thinking_content"), str) and resp["thinking_content"]:
                        t_d, _ = self._route_text("THINK", resp["thinking_content"])
                        thinking_delta += t_d
                    if isinstance(resp.get("content"), str) and resp["content"]:
                        _, c_d = self._route_text("RESPONSE", resp["content"])
                        content_delta += c_d
            return thinking_delta, content_delta

        # Fragment list append: {"p": "response/fragments", "o": "APPEND", "v": [{...}]}
        if isinstance(v, list) and "fragments" in effective_path.lower():
            t_d, c_d = self._handle_fragments_list(v)
            thinking_delta += t_d
            content_delta += c_d
            return thinking_delta, content_delta

        # String token delta:
        # - Explicit content path: {"p": "response/fragments/-1/content", "o": "APPEND", "v": "hi"}
        # - Shorthand carry-forward: {"v": "hi"} (has no 'p', inherits _active_text_kind)
        if isinstance(v, str):
            if has_explicit_p:
                target_kind = self._kind_for_path(effective_path)
            else:
                target_kind = self._active_text_kind
            if target_kind:
                t_d, c_d = self._route_text(target_kind, v)
                thinking_delta += t_d
                content_delta += c_d
            return thinking_delta, content_delta

        return thinking_delta, content_delta

    def feed(self, raw_data: str, event_name: str = "") -> ParsedDelta:
        """Process one SSE `data:` payload string and return any incremental deltas."""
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

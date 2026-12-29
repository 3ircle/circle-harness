import json
import re
from typing import List, Dict, Any


def extract_balanced_json_objects(text: str) -> List[dict]:
    """
    Extracts all valid top-level JSON objects from text by tracking brace depth.
    Handles nested braces, strings, escapes cleanly.
    """
    objects = []
    i = 0
    n = len(text)

    while i < n:
        if text[i] == '{':
            start = i
            depth = 0
            in_string = False
            escape = False

            for j in range(start, n):
                char = text[j]

                if escape:
                    escape = False
                    continue

                if char == '\\' and in_string:
                    escape = True
                    continue

                if char == '"':
                    in_string = not in_string
                    continue

                if not in_string:
                    if char == '{':
                        depth += 1
                    elif char == '}':
                        depth -= 1
                        if depth == 0:
                            candidate = text[start:j + 1]
                            try:
                                parsed = json.loads(candidate)
                                if isinstance(parsed, dict):
                                    objects.append(parsed)
                                    i = j
                            except json.JSONDecodeError:
                                pass
                            break
        i += 1

    return objects


def _safe_json_loads(raw: str):
    """Loads JSON, tolerating unescaped Windows backslashes (e.g. C:\\Users\\...) in DSML payloads."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Escape lone backslashes that aren't valid JSON escape sequences
        fixed = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', raw)
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            return None


def parse_dsml_tool_calls(text: str) -> List[Dict[str, Any]]:
    """
    Parses DeepSeek's native DSML XML-style tool invocation format when the model
    emits `<｜DSML｜invoke name="...">...</｜DSML｜invoke>` instead of JSON blocks.
    """
    if "DSML" not in text:
        return []

    results: List[Dict[str, Any]] = []
    invoke_pattern = re.compile(
        r'<[|｜]+DSML[|｜]+\s*invoke\s+name="([^"]+)"[^>]*>([\s\S]*?)</[|｜]+DSML[|｜]+\s*invoke>',
        re.IGNORECASE,
    )
    param_pattern = re.compile(
        r'<[|｜]+DSML[|｜]+\s*parameter\s+name="([^"]+)"(?:\s+string="(true|false)")?[^>]*>([\s\S]*?)</[|｜]+DSML[|｜]+\s*parameter>',
        re.IGNORECASE,
    )

    for inv_match in invoke_pattern.finditer(text):
        tool_name = inv_match.group(1).strip()
        body = inv_match.group(2)
        params: Dict[str, Any] = {}

        for p_match in param_pattern.finditer(body):
            p_name = p_match.group(1).strip()
            is_string_attr = (p_match.group(2) or "true").lower()
            p_val_raw = p_match.group(3).strip()

            if p_name == "params":
                parsed = _safe_json_loads(p_val_raw)
                if isinstance(parsed, dict):
                    params.update(parsed)
                    continue

            if is_string_attr == "false":
                parsed = _safe_json_loads(p_val_raw)
                params[p_name] = parsed if parsed is not None else p_val_raw
            else:
                params[p_name] = p_val_raw

        if tool_name:
            results.append({"tool": tool_name, "params": params})

    return results


def parse_tool_calls(text: str) -> List[Dict[str, Any]]:
    """
    Extracts tool call objects from LLM output.
    Supports:
    1. Fenced JSON code blocks (```json ... ```)
    2. Raw balanced JSON objects containing a "tool" key
    3. DeepSeek native DSML tool calls (<｜DSML｜invoke name="...">)
    """
    if not text:
        return []

    results = []

    # 1. Search inside fenced code blocks: ```(?:json)? ... ```
    fence_pattern = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
    for match in fence_pattern.finditer(text):
        snippet = match.group(1).strip()
        parsed_objs = extract_balanced_json_objects(snippet)
        for obj in parsed_objs:
            if "tool" in obj and isinstance(obj["tool"], str):
                results.append({
                    "tool": obj["tool"].strip(),
                    "params": obj.get("params", {}) if isinstance(obj.get("params"), dict) else {}
                })

    if results:
        return results

    # 2. Search entire text for balanced JSON objects
    parsed_objs = extract_balanced_json_objects(text)
    for obj in parsed_objs:
        if "tool" in obj and isinstance(obj["tool"], str):
            results.append({
                "tool": obj["tool"].strip(),
                "params": obj.get("params", {}) if isinstance(obj.get("params"), dict) else {}
            })

    if results:
        return results

    # 3. Fallback: DeepSeek native DSML XML-style tool calls
    return parse_dsml_tool_calls(text)

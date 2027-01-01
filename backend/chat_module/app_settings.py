import json
import threading
from pathlib import Path
from typing import Any, Dict

from django.conf import settings

_LOCK = threading.Lock()

SUPPORTED_PROVIDERS = ("deepseek", "qwen", "chatgpt", "zai")
SUPPORTED_PERMISSION_MODES = ("manual", "accept_edits", "plan", "bypass_permissions")
SUPPORTED_THEMES = ("claude", "obsidian", "midnight", "light")

DEFAULT_SETTINGS: Dict[str, Any] = {
    "message_delay_seconds": 0.0,
    "random_jitter_seconds": 0.0,
    "active_provider": "deepseek",
    "default_permission_mode": "manual",
    "max_steps": 12,
    "theme": "claude",
}

MIN_DELAY_SECONDS = 0.0
MAX_DELAY_SECONDS = 300.0
MIN_JITTER_SECONDS = 0.0
MAX_JITTER_SECONDS = 30.0
MIN_MAX_STEPS = 1
MAX_MAX_STEPS = 30


def _settings_file_path() -> Path:
    data_dir = Path(getattr(settings, "DATA_DIR", settings.BASE_DIR)).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "circle_settings.json"


def _clamp_float(value: Any, low: float, high: float, default: float = 0.0) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN guard
        return default
    return round(max(low, min(high, num)), 2)


def _clamp_int(value: Any, low: int, high: int, default: int = 12) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


def _normalize_provider(value: Any) -> str:
    cleaned = str(value or "").strip().lower()
    return cleaned if cleaned in SUPPORTED_PROVIDERS else "deepseek"


def _normalize_permission_mode(value: Any) -> str:
    cleaned = str(value or "").strip().lower()
    return cleaned if cleaned in SUPPORTED_PERMISSION_MODES else "manual"


def _normalize_theme(value: Any) -> str:
    cleaned = str(value or "").strip().lower()
    return cleaned if cleaned in SUPPORTED_THEMES else "claude"


def _load_locked(path: Path) -> Dict[str, Any]:
    result = dict(DEFAULT_SETTINGS)
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if "message_delay_seconds" in raw:
                    result["message_delay_seconds"] = _clamp_float(
                        raw["message_delay_seconds"], MIN_DELAY_SECONDS, MAX_DELAY_SECONDS, 0.0
                    )
                if "random_jitter_seconds" in raw:
                    result["random_jitter_seconds"] = _clamp_float(
                        raw["random_jitter_seconds"], MIN_JITTER_SECONDS, MAX_JITTER_SECONDS, 0.0
                    )
                if "active_provider" in raw:
                    result["active_provider"] = _normalize_provider(raw["active_provider"])
                if "default_permission_mode" in raw:
                    result["default_permission_mode"] = _normalize_permission_mode(raw["default_permission_mode"])
                if "max_steps" in raw:
                    result["max_steps"] = _clamp_int(raw["max_steps"], MIN_MAX_STEPS, MAX_MAX_STEPS, 12)
                if "theme" in raw:
                    result["theme"] = _normalize_theme(raw["theme"])
        except (OSError, ValueError):
            pass
    return result


def get_app_settings() -> Dict[str, Any]:
    with _LOCK:
        return _load_locked(_settings_file_path())


def update_app_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        path = _settings_file_path()
        current = _load_locked(path)

        if "message_delay_seconds" in updates and updates["message_delay_seconds"] is not None:
            current["message_delay_seconds"] = _clamp_float(
                updates["message_delay_seconds"], MIN_DELAY_SECONDS, MAX_DELAY_SECONDS, 0.0
            )
        if "random_jitter_seconds" in updates and updates["random_jitter_seconds"] is not None:
            current["random_jitter_seconds"] = _clamp_float(
                updates["random_jitter_seconds"], MIN_JITTER_SECONDS, MAX_JITTER_SECONDS, 0.0
            )
        if "active_provider" in updates and updates["active_provider"] is not None:
            current["active_provider"] = _normalize_provider(updates["active_provider"])
        if "default_permission_mode" in updates and updates["default_permission_mode"] is not None:
            current["default_permission_mode"] = _normalize_permission_mode(updates["default_permission_mode"])
        if "max_steps" in updates and updates["max_steps"] is not None:
            current["max_steps"] = _clamp_int(updates["max_steps"], MIN_MAX_STEPS, MAX_MAX_STEPS, 12)
        if "theme" in updates and updates["theme"] is not None:
            current["theme"] = _normalize_theme(updates["theme"])

        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(path)
        return current


def get_message_delay_seconds() -> float:
    return float(get_app_settings().get("message_delay_seconds", 0.0))


def get_random_jitter_seconds() -> float:
    return float(get_app_settings().get("random_jitter_seconds", 0.0))


def get_active_provider() -> str:
    return str(get_app_settings().get("active_provider", "deepseek"))


def get_default_max_steps() -> int:
    return int(get_app_settings().get("max_steps", 12))

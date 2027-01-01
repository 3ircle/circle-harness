import asyncio
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .base import (
    Attachment,
    BaseChatProvider,
    BrowserStatus,
    ChatResponse,
    ChunkCallback,
    StreamChunk,
)
from .zai_sse_parser import ZaiSSEParser


ZAI_SESSION_URL_RE = re.compile(r"/c/([a-zA-Z0-9_\-]+)")
ZAI_SAFE_TEXTAREA_SELECTOR = (
    'textarea#chat-input, '
    'textarea[placeholder*="Ask" i], '
    'textarea[placeholder*="Message" i], '
    'textarea[placeholder*="Send" i], '
    'textarea:not([readonly]):not([aria-hidden="true"]):not(.ime-text-area):not(.inputarea)'
)


def _resolve_zai_hook_script_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "providers_module" / "scripts" / "zai_stream_hook.js"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "scripts" / "zai_stream_hook.js"


ZAI_HOOK_SCRIPT_PATH = _resolve_zai_hook_script_path()


@dataclass
class _ZaiActiveTurnState:
    parser: ZaiSSEParser = field(default_factory=ZaiSSEParser)
    started_event: asyncio.Event = field(default_factory=asyncio.Event)
    finished_event: asyncio.Event = field(default_factory=asyncio.Event)
    on_chunk: Optional[ChunkCallback] = None
    error: Optional[str] = None
    cancelled: bool = False
    stream_url: str = ""
    sample_raw_sse: List[str] = field(default_factory=list)
    logged_unparsed_sse: bool = False
    last_activity: float = field(default_factory=time.monotonic)


class ZaiBrowserProvider(BaseChatProvider):
    """
    Playwright-powered browser automation provider for Z.ai Chat (`chat.z.ai`).

    Key features:
    - Dedicated persistent Chrome/Chromium profile (`zai_profile`) isolated from other providers.
    - Real-time SSE interception for Z.ai native `chat:completion` envelopes (including
      `phase`, `delta_content`, `edit_content`/`edit_index`) and OpenAI/GLM-compatible streams.
    - Automatic live DOM extraction fallback with clean Markdown reconstruction and
      reasoning/thinking separation.
    - Multi-strategy file upload (direct `input[type="file"]` with `+`/attach menu
      `filechooser` fallback) and human-in-the-loop login/verification detection.
    """

    provider_name = "zai"

    def __init__(
        self,
        *,
        base_url: str = "https://chat.z.ai",
        profile_dir: Optional[str] = None,
        browser_channel: Optional[str] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        data_root = Path(os.environ.get("CIRCLE_DATA_DIR", "").strip() or Path(__file__).resolve().parent.parent)
        env_zai_profile = os.environ.get("CIRCLE_ZAI_PROFILE_DIR", "").strip()
        env_shared_profile = os.environ.get("CIRCLE_BROWSER_PROFILE_DIR", "").strip()

        if profile_dir:
            resolved_profile = Path(profile_dir)
        elif env_zai_profile:
            resolved_profile = Path(env_zai_profile)
        elif env_shared_profile:
            resolved_profile = Path(env_shared_profile).resolve().parent / "zai_profile"
        else:
            resolved_profile = data_root / ".circle_browser" / "zai_profile"

        self.profile_dir = resolved_profile.resolve()
        self.requested_channel = browser_channel or os.environ.get("CIRCLE_BROWSER_CHANNEL", "").strip() or None

        self._playwright = None
        self._context = None
        self._page = None
        self._headless: bool = False
        self._active_channel: str = ""
        self._last_error: Optional[str] = None

        self._lifecycle_lock = asyncio.Lock()
        self._send_lock = asyncio.Lock()
        self._busy: bool = False
        self._active_turn: Optional[_ZaiActiveTurnState] = None
        self.debug_sse: bool = os.environ.get("CIRCLE_DEBUG_SSE", "").lower() in ("1", "true", "yes")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _is_page_alive(self) -> bool:
        try:
            return self._context is not None and self._page is not None and not self._page.is_closed()
        except Exception:
            return False

    def _extract_session_id_from_url(self, url: str) -> Optional[str]:
        if not url:
            return None
        match = ZAI_SESSION_URL_RE.search(url)
        return match.group(1) if match else None

    def _emit_chunk(self, callback: Optional[ChunkCallback], chunk: StreamChunk) -> None:
        if not callback:
            return
        try:
            callback(chunk)
        except Exception:
            pass

    def _on_js_stream_event(self, _source: Any, payload: Any) -> None:
        """Bridge callback invoked by injected JS on every SSE lifecycle event/line."""
        turn = self._active_turn
        if not turn or not isinstance(payload, dict):
            return

        event_type = payload.get("type", "")
        turn.last_activity = time.monotonic()

        if event_type == "stream_start":
            turn.stream_url = str(payload.get("url") or "")
            turn.started_event.set()
            if self.debug_sse:
                print(f"[ZAI SSE DEBUG] stream_start url={turn.stream_url}")
            self._emit_chunk(
                turn.on_chunk,
                StreamChunk(
                    chunk_type="status",
                    delta="streaming",
                    session_id=turn.parser.session_id,
                    model=turn.parser.model,
                    metadata={"source": "network-stream", "url": turn.stream_url},
                ),
            )
            return

        if event_type == "sse_line":
            raw = payload.get("raw", "")
            sse_event = payload.get("event", "")
            if len(turn.sample_raw_sse) < 6:
                turn.sample_raw_sse.append(f"ev={sse_event!r} data={str(raw)[:200]}")
            if self.debug_sse:
                print(f"[ZAI SSE DEBUG] event={sse_event!r} data={str(raw)[:220]}")
            delta = turn.parser.feed(raw, event_name=sse_event)
            sid = delta.session_id or self._extract_session_id_from_url(str(payload.get("pageUrl") or ""))

            if delta.thinking_delta:
                self._emit_chunk(
                    turn.on_chunk,
                    StreamChunk(
                        chunk_type="thinking",
                        delta=delta.thinking_delta,
                        accumulated_content=turn.parser.accumulated_content,
                        accumulated_thinking=turn.parser.accumulated_thinking,
                        session_id=sid,
                        model=delta.model or turn.parser.model,
                    ),
                )

            if delta.content_delta:
                self._emit_chunk(
                    turn.on_chunk,
                    StreamChunk(
                        chunk_type="content",
                        delta=delta.content_delta,
                        accumulated_content=turn.parser.accumulated_content,
                        accumulated_thinking=turn.parser.accumulated_thinking,
                        session_id=sid,
                        model=delta.model or turn.parser.model,
                    ),
                )
            return

        if event_type == "stream_end":
            turn.finished_event.set()
            return

        if event_type == "stream_error":
            turn.error = str(payload.get("error") or "Unknown stream error")
            turn.finished_event.set()

    async def _launch_persistent_context(self, headless: bool) -> Tuple[Any, str]:
        self.profile_dir.mkdir(parents=True, exist_ok=True)

        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]

        channels_to_try: List[Optional[str]]
        if self.requested_channel:
            channels_to_try = [self.requested_channel]
        else:
            channels_to_try = ["chrome", "msedge", None]

        last_exc: Optional[Exception] = None
        for channel in channels_to_try:
            kwargs: Dict[str, Any] = {
                "user_data_dir": str(self.profile_dir),
                "headless": headless,
                "args": launch_args,
                "ignore_default_args": ["--enable-automation"],
            }
            if headless:
                kwargs["viewport"] = {"width": 1366, "height": 900}
            else:
                kwargs["no_viewport"] = True

            if channel:
                kwargs["channel"] = channel

            try:
                ctx = await self._playwright.chromium.launch_persistent_context(**kwargs)
                return ctx, (channel or "chromium")
            except Exception as exc:
                last_exc = exc
                continue

        raise RuntimeError(
            f"Failed to launch Chromium/Chrome via Playwright for Z.ai. Last error: {last_exc}"
        )

    async def _close_internal(self) -> None:
        self._active_turn = None
        if self._context is not None:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None
            self._page = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    # ------------------------------------------------------------------
    # Lifecycle API
    # ------------------------------------------------------------------
    async def start(self, headless: bool = False) -> BrowserStatus:
        async with self._lifecycle_lock:
            if self._is_page_alive() and self._headless == headless:
                return await self.get_status(check_auth=True)

            if self._context is not None or self._playwright is not None:
                await self._close_internal()

            try:
                from playwright.async_api import async_playwright
            except ImportError as exc:
                self._last_error = "Playwright is not installed. Run `pip install playwright`."
                raise RuntimeError(self._last_error) from exc

            try:
                self._playwright = await async_playwright().start()
                self._context, self._active_channel = await self._launch_persistent_context(headless=headless)
                self._headless = headless
                self._last_error = None

                await self._context.expose_binding("__circleStreamEvent", self._on_js_stream_event)
                hook_source = ZAI_HOOK_SCRIPT_PATH.read_text(encoding="utf-8")
                await self._context.add_init_script(script=hook_source)

                pages = self._context.pages
                self._page = pages[0] if pages else await self._context.new_page()

                current = self._page.url or ""
                if not current.startswith(self.base_url):
                    await self._page.goto(self.base_url, wait_until="domcontentloaded", timeout=45000)
                else:
                    try:
                        await self._page.evaluate(hook_source)
                    except Exception:
                        pass

                return await self.get_status(check_auth=True)
            except Exception as exc:
                self._last_error = str(exc)
                await self._close_internal()
                raise

    async def stop(self) -> BrowserStatus:
        async with self._lifecycle_lock:
            await self._close_internal()
            return BrowserStatus(
                provider=self.provider_name,
                running=False,
                headless=self._headless,
                logged_in=False,
                busy=False,
                current_url="",
                session_id=None,
                profile_dir=str(self.profile_dir),
                browser_channel=self._active_channel,
                last_error=self._last_error,
            )

    async def get_status(self, check_auth: bool = True) -> BrowserStatus:
        running = self._is_page_alive()
        current_url = ""
        session_id = None
        logged_in = False
        needs_human_action = False
        human_action_reason = None

        if running and self._page is not None:
            try:
                current_url = self._page.url or ""
                session_id = self._extract_session_id_from_url(current_url)
                if check_auth and not self._busy:
                    human_check = await self.check_human_action_needed()
                    needs_human_action = human_check["needed"]
                    human_action_reason = human_check["reason"]
                    logged_in = await self.check_logged_in()
                    if not logged_in and not needs_human_action:
                        needs_human_action = True
                        human_action_reason = "login_required"
                elif self._busy:
                    logged_in = True
            except Exception as exc:
                self._last_error = str(exc)

        return BrowserStatus(
            provider=self.provider_name,
            running=running,
            headless=self._headless,
            logged_in=logged_in,
            busy=self._busy,
            needs_human_action=needs_human_action,
            human_action_reason=human_action_reason,
            current_url=current_url,
            session_id=session_id,
            profile_dir=str(self.profile_dir),
            browser_channel=self._active_channel,
            last_error=self._last_error,
        )

    async def check_human_action_needed(self) -> Dict[str, Any]:
        """
        Passively detects whether Z.ai Chat currently requires user login or
        human verification (e.g., auth redirect, login modal, Turnstile/captcha).
        """
        if not self._is_page_alive() or self._page is None:
            return {"needed": False, "reason": None, "url": ""}

        try:
            url = self._page.url or ""
            lower_url = url.lower()
            if "/sign_in" in lower_url or "/signin" in lower_url or "/login" in lower_url or "/auth" in lower_url:
                return {"needed": True, "reason": "login_required", "url": url}

            state = await self._page.evaluate(
                """() => {
                    const isVisible = (el) => {
                        if (!el) return false;
                        const style = window.getComputedStyle(el);
                        if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
                            return false;
                        }
                        const rect = el.getBoundingClientRect();
                        return rect.width > 10 && rect.height > 10;
                    };

                    const pwd = document.querySelector('input[type="password"]');
                    if (isVisible(pwd)) {
                        return 'login_required';
                    }

                    const challengeSelectors = [
                        'iframe[src*="challenges.cloudflare.com"]',
                        'iframe[src*="turnstile"]',
                        'iframe[src*="hcaptcha"]',
                        'iframe[src*="recaptcha"]',
                        'iframe[src*="captcha"]',
                        '#cf-turnstile',
                        '.cf-turnstile',
                        '.geetest_panel',
                        '[class*="captcha-modal"]',
                        '[id*="challenge-running"]'
                    ];
                    for (const sel of challengeSelectors) {
                        const el = document.querySelector(sel);
                        if (isVisible(el)) {
                            return 'verification_required';
                        }
                    }

                    const title = (document.title || '').toLowerCase();
                    if (title.includes('just a moment') || title.includes('attention required') || title.includes('verify')) {
                        return 'verification_required';
                    }
                    return null;
                }"""
            )
            return {
                "needed": bool(state),
                "reason": state,
                "url": url,
            }
        except Exception:
            return {"needed": False, "reason": None, "url": ""}

    async def check_logged_in(self) -> bool:
        if not self._is_page_alive() or self._page is None:
            return False

        try:
            url = (self._page.url or "").lower()
            if "/sign_in" in url or "/signin" in url or "/login" in url or "/auth" in url:
                return False

            result = await self._page.evaluate(
                """() => {
                    const pwd = document.querySelector('input[type="password"]');
                    if (pwd) {
                        const r = pwd.getBoundingClientRect();
                        if (r.width > 10 && r.height > 10) return false;
                    }

                    const inputs = Array.from(
                        document.querySelectorAll(
                            'textarea#chat-input, textarea[placeholder*="Ask" i], textarea[placeholder*="Message" i], textarea[placeholder*="Send" i], textarea:not([readonly]):not([aria-hidden="true"]):not(.ime-text-area):not(.inputarea), [contenteditable="true"]:not([aria-hidden="true"])'
                        )
                    ).filter(el => !el.closest('.monaco-editor'));
                    const visibleInput = inputs.some(el => {
                        const rect = el.getBoundingClientRect();
                        return rect.width > 80 && rect.height > 16;
                    });
                    return visibleInput;
                }"""
            )
            return bool(result)
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Navigation & Controls
    # ------------------------------------------------------------------
    async def open_new_chat(self) -> Dict[str, Any]:
        if not self._is_page_alive() or self._page is None:
            raise RuntimeError("Browser is not running. Call start() first.")

        await self._page.goto(self.base_url, wait_until="domcontentloaded", timeout=30000)
        await self._wait_for_chat_input(timeout=15.0)
        url = self._page.url or self.base_url
        return {
            "url": url,
            "session_id": self._extract_session_id_from_url(url),
        }

    async def navigate_to_session(self, session_id: str) -> Dict[str, Any]:
        if not self._is_page_alive() or self._page is None:
            raise RuntimeError("Browser is not running. Call start() first.")

        clean_id = (session_id or "").strip()
        if not clean_id:
            raise ValueError("session_id must be a non-empty string.")

        target_url = f"{self.base_url}/c/{clean_id}"
        if (self._page.url or "").rstrip("/") != target_url.rstrip("/"):
            await self._page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            await self._wait_for_chat_input(timeout=15.0)

        url = self._page.url or target_url
        return {
            "url": url,
            "session_id": self._extract_session_id_from_url(url) or clean_id,
        }

    async def stop_generation(self) -> bool:
        if self._active_turn is not None:
            self._active_turn.cancelled = True
            self._active_turn.finished_event.set()

        if not self._is_page_alive() or self._page is None:
            return False

        try:
            clicked = await self._page.evaluate(
                """() => {
                    const directStop = document.querySelector(
                        'button[aria-label*="Stop" i], button[title*="Stop" i], button#stop-button, [data-testid="stop-button"]'
                    );
                    if (directStop) {
                        directStop.click();
                        return true;
                    }
                    const buttons = Array.from(document.querySelectorAll('button, div[role="button"]'));
                    for (const b of buttons) {
                        const aria = (b.getAttribute('aria-label') || '').toLowerCase();
                        const title = (b.getAttribute('title') || '').toLowerCase();
                        const txt = (b.textContent || '').toLowerCase();
                        if (aria.includes('stop') || title.includes('stop') || txt.includes('stop') || txt.includes('توقف') || txt.includes('停止')) {
                            b.click();
                            return true;
                        }
                    }
                    return false;
                }"""
            )
            return bool(clicked)
        except Exception:
            return False

    # ------------------------------------------------------------------
    # DOM Interaction Helpers
    # ------------------------------------------------------------------
    async def _locate_composer_input(self):
        assert self._page is not None
        candidates = [
            self._page.locator("textarea#chat-input").first,
            self._page.locator('textarea[placeholder*="Ask" i]').first,
            self._page.locator('textarea[placeholder*="Message" i]').first,
            self._page.locator('textarea[placeholder*="Send" i]').first,
            self._page.locator(
                'textarea:not([readonly]):not([aria-hidden="true"]):not(.ime-text-area):not(.inputarea)'
            ).last,
            self._page.locator('[contenteditable="true"]:not([aria-hidden="true"])').last,
        ]
        for loc in candidates:
            try:
                if await loc.count() > 0 and await loc.is_visible():
                    return loc
            except Exception:
                continue
        return self._page.locator(ZAI_SAFE_TEXTAREA_SELECTOR).last

    async def _wait_for_chat_input(self, timeout: float = 15.0) -> None:
        assert self._page is not None
        locator = self._page.locator(
            f'{ZAI_SAFE_TEXTAREA_SELECTOR}, [contenteditable="true"]:not([aria-hidden="true"])'
        ).last
        await locator.wait_for(state="visible", timeout=int(timeout * 1000))

    async def _try_direct_file_input(self, payloads: List[Dict[str, Any]]) -> bool:
        assert self._page is not None
        try:
            all_inputs = self._page.locator('input[type="file"]')
            input_count = await all_inputs.count()
            if input_count == 0:
                return False

            chosen_idx = -1
            for idx in range(input_count):
                acc = (await all_inputs.nth(idx).get_attribute("accept") or "").strip().lower()
                if acc and acc.startswith("image/") and "text" not in acc and ".md" not in acc:
                    continue
                chosen_idx = idx
                break
            if chosen_idx == -1:
                chosen_idx = 0

            await all_inputs.nth(chosen_idx).set_input_files(payloads)
            return True
        except Exception as exc:
            print(f"[Z.ai Browser] Direct input[type=file] attach failed: {exc}")
            return False

    async def _try_click_trigger_and_upload(self, trigger_locator, payloads: List[Dict[str, Any]]) -> bool:
        assert self._page is not None
        try:
            if await trigger_locator.count() == 0 or not await trigger_locator.is_visible():
                return False
        except Exception:
            return False

        # Case A: Trigger opens a native file chooser directly
        try:
            async with self._page.expect_file_chooser(timeout=1800) as fc_info:
                await trigger_locator.click()
            file_chooser = await fc_info.value
            await file_chooser.set_files(payloads)
            return True
        except Exception:
            # Not a direct filechooser — it may have opened a menu or injected input[type="file"]
            pass

        await asyncio.sleep(0.35)

        # Case B: Trigger dynamically mounted an <input type="file">
        if await self._try_direct_file_input(payloads):
            return True

        # Case C: Trigger opened a dropdown/popover menu with an Upload / File item
        menu_items = self._page.locator(
            '[role="menuitem"], [role="option"], [data-melt-dropdown-menu-item], [class*="menu-item"], [class*="dropdown"] button, [role="menu"] button'
        )
        try:
            m_count = await menu_items.count()
            target_item = None
            for idx in range(m_count):
                cand = menu_items.nth(idx)
                try:
                    if not await cand.is_visible():
                        continue
                    txt = (await cand.inner_text() or "").strip().lower()
                    aria = (await cand.get_attribute("aria-label") or "").strip().lower()
                    combined = f"{txt} {aria}"
                    if any(
                        kw in combined
                        for kw in (
                            "upload",
                            "attach",
                            "file",
                            "document",
                            "from computer",
                            "local",
                            "فایل",
                            "آپلود",
                            "上传",
                            "文件",
                            "附件",
                        )
                    ):
                        target_item = cand
                        break
                except Exception:
                    continue

            if target_item is not None:
                try:
                    async with self._page.expect_file_chooser(timeout=3500) as fc_info:
                        await target_item.click()
                    file_chooser = await fc_info.value
                    await file_chooser.set_files(payloads)
                    return True
                except Exception:
                    await asyncio.sleep(0.3)
                    if await self._try_direct_file_input(payloads):
                        return True
        except Exception:
            pass

        # Dismiss any menu we opened before trying the next candidate
        try:
            await self._page.keyboard.press("Escape")
            await asyncio.sleep(0.15)
        except Exception:
            pass
        return False

    async def _attach_files(self, attachments: List[Attachment]) -> None:
        if not attachments or self._page is None:
            return

        payloads = [
            {
                "name": att.filename,
                "mimeType": att.mime_type,
                "buffer": att.to_bytes(),
            }
            for att in attachments
        ]

        # Strategy 1: Direct hidden <input type="file"> (Open WebUI / Z.ai)
        attached = await self._try_direct_file_input(payloads)

        # Strategy 2: Known upload / attach / more / `+` trigger buttons
        if not attached:
            trigger_selectors = [
                'button#upload-btn',
                'button#files-upload-btn',
                'button[data-testid*="upload" i]',
                'button[data-testid*="attach" i]',
                'button[data-testid*="plus" i]',
                'button[aria-label*="Upload" i]',
                'button[aria-label*="Attach" i]',
                'button[aria-label*="Add file" i]',
                'button[aria-label*="Add content" i]',
                'button[aria-label*="More" i]',
                'button[title*="Upload" i]',
                'button[title*="Attach" i]',
                'button[title*="More" i]',
                'button[aria-label*="آپلود"]',
                'button[aria-label*="فایل"]',
                'button[aria-label*="上传"]',
                'button[aria-label*="附件"]',
            ]
            for sel in trigger_selectors:
                loc = self._page.locator(sel).first
                if await self._try_click_trigger_and_upload(loc, payloads):
                    attached = True
                    break

        # Strategy 3: Leftmost icon-only button inside the composer toolbar (`+` / paperclip)
        if not attached:
            candidate_index = await self._page.evaluate(
                """() => {
                    const inputEl =
                        document.querySelector('textarea#chat-input') ||
                        document.querySelector('textarea[placeholder*="Ask" i]') ||
                        document.querySelector('textarea[placeholder*="Message" i]') ||
                        Array.from(
                            document.querySelectorAll('textarea:not([readonly]):not([aria-hidden="true"]):not(.ime-text-area):not(.inputarea)')
                        ).filter(el => !el.closest('.monaco-editor')).pop() ||
                        Array.from(document.querySelectorAll('[contenteditable="true"]:not([aria-hidden="true"])')).pop();
                    if (!inputEl) return -1;

                    let container = inputEl.parentElement;
                    for (let depth = 0; depth < 6 && container; depth++) {
                        const buttons = Array.from(container.querySelectorAll('button')).filter((b) => {
                            if (b.disabled) return false;
                            const r = b.getBoundingClientRect();
                            if (r.width < 18 || r.width > 56 || r.height < 18 || r.height > 56) return false;
                            if (!b.querySelector('svg')) return false;
                            const txt = (b.textContent || '').trim();
                            return txt.length <= 2;
                        });
                        if (buttons.length >= 2) {
                            buttons.sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left);
                            const allButtons = Array.from(document.querySelectorAll('button'));
                            return allButtons.indexOf(buttons[0]);
                        }
                        container = container.parentElement;
                    }
                    return -1;
                }"""
            )
            if isinstance(candidate_index, int) and candidate_index >= 0:
                leftmost_btn = self._page.locator("button").nth(candidate_index)
                if await self._try_click_trigger_and_upload(leftmost_btn, payloads):
                    attached = True

        if not attached:
            diag = await self._page.evaluate(
                """() => {
                    const inputEl = document.querySelector('textarea, [contenteditable="true"]');
                    const scope = inputEl ? (inputEl.closest('form') || inputEl.parentElement?.parentElement?.parentElement || document.body) : document.body;
                    const fileInputs = document.querySelectorAll('input[type="file"]').length;
                    const btns = Array.from(scope.querySelectorAll('button')).slice(0, 12).map((b) => ({
                        id: b.id || '',
                        aria: b.getAttribute('aria-label') || '',
                        title: b.getAttribute('title') || '',
                        text: (b.textContent || '').trim().slice(0, 24),
                    }));
                    return { fileInputs, btns };
                }"""
            )
            print(f"[Z.ai Browser] Upload trigger diagnostic: {diag}")
            raise RuntimeError(
                f"No file upload input found on the Z.ai chat page. (file_inputs={diag.get('fileInputs')})"
            )

        # Wait briefly for upload / processing indicator to finish
        await asyncio.sleep(0.8)
        upload_deadline = time.monotonic() + 18.0
        while time.monotonic() < upload_deadline:
            upload_state = await self._page.evaluate(
                """() => {
                    const loadingHints = document.querySelectorAll(
                        '[class*="uploading"], [class*="loading"], [class*="spinner"], [class*="progress"]'
                    );
                    let stillUploading = false;
                    for (const el of loadingHints) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 4 && rect.height > 4 && rect.top > window.innerHeight * 0.25) {
                            stillUploading = true;
                            break;
                        }
                    }
                    const sendBtn = document.querySelector('button#send-message-button, button[type="submit"]');
                    const sendDisabled = Boolean(
                        sendBtn && (
                            sendBtn.disabled ||
                            sendBtn.getAttribute('aria-disabled') === 'true'
                        )
                    );
                    return { stillUploading, sendDisabled };
                }"""
            )
            if not upload_state.get("stillUploading") and not upload_state.get("sendDisabled"):
                break
            await asyncio.sleep(0.4)
        await asyncio.sleep(0.6)

    async def _get_input_value_length(self) -> int:
        if not self._is_page_alive() or self._page is None:
            return 0
        try:
            return int(
                await self._page.evaluate(
                    """() => {
                        const ta =
                            document.querySelector('textarea#chat-input') ||
                            document.querySelector('textarea[placeholder*="Ask" i]') ||
                            document.querySelector('textarea[placeholder*="Message" i]') ||
                            Array.from(
                                document.querySelectorAll('textarea:not([readonly]):not([aria-hidden="true"]):not(.ime-text-area):not(.inputarea)')
                            ).filter(el => !el.closest('.monaco-editor')).pop();
                        if (ta) return (ta.value || '').trim().length;
                        const ed = Array.from(document.querySelectorAll('[contenteditable="true"]:not([aria-hidden="true"])')).pop();
                        if (ed) return (ed.innerText || '').trim().length;
                        return 0;
                    }"""
                )
            )
        except Exception:
            return 0

    async def _click_send_button_dom(self) -> bool:
        assert self._page is not None
        return bool(
            await self._page.evaluate(
                """() => {
                    const isDisabled = (el) =>
                        Boolean(el.disabled) ||
                        el.getAttribute('aria-disabled') === 'true' ||
                        (el.className && String(el.className).toLowerCase().includes('disabled'));

                    const directSelectors = [
                        'button#send-message-button',
                        'button[data-testid="send-button"]',
                        'button[aria-label*="Send" i]',
                        'button[type="submit"]'
                    ];
                    for (const sel of directSelectors) {
                        const el = document.querySelector(sel);
                        if (el && !isDisabled(el)) {
                            el.click();
                            return true;
                        }
                    }

                    const buttons = Array.from(document.querySelectorAll('button, div[role="button"]'));
                    for (const btn of buttons) {
                        if (isDisabled(btn)) continue;
                        const aria = (btn.getAttribute('aria-label') || '').toLowerCase();
                        const title = (btn.getAttribute('title') || '').toLowerCase();
                        const testId = (btn.getAttribute('data-testid') || '').toLowerCase();
                        if (
                            aria.includes('send') ||
                            title.includes('send') ||
                            testId.includes('send') ||
                            aria.includes('ارسال') ||
                            aria.includes('发送')
                        ) {
                            btn.click();
                            return true;
                        }
                    }

                    const inputEl =
                        document.querySelector('textarea#chat-input') ||
                        Array.from(
                            document.querySelectorAll('textarea:not([readonly]):not([aria-hidden="true"]):not(.ime-text-area):not(.inputarea)')
                        ).filter(el => !el.closest('.monaco-editor')).pop() ||
                        Array.from(document.querySelectorAll('[contenteditable="true"]:not([aria-hidden="true"])')).pop();
                    if (inputEl) {
                        let container = inputEl.parentElement;
                        for (let depth = 0; depth < 6 && container; depth++) {
                            const candidates = Array.from(
                                container.querySelectorAll('button, div[role="button"]')
                            ).filter((b) => {
                                if (isDisabled(b)) return false;
                                if (b.querySelector('input[type="file"]')) return false;
                                const txt = (b.textContent || '').trim().toLowerCase();
                                if (txt.includes('think') || txt.includes('search') || txt.length > 12) return false;
                                const rect = b.getBoundingClientRect();
                                return rect.width >= 20 && rect.width <= 60 && rect.height >= 20 && rect.height <= 60 && Boolean(b.querySelector('svg'));
                            });
                            if (candidates.length > 0) {
                                candidates.sort((a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right);
                                candidates[0].click();
                                return true;
                            }
                            container = container.parentElement;
                        }
                    }
                    return false;
                }"""
            )
        )

    async def _fill_prompt_and_send(self, text: str) -> None:
        assert self._page is not None
        await self._wait_for_chat_input(timeout=15.0)

        wait_idle_deadline = time.monotonic() + 10.0
        while time.monotonic() < wait_idle_deadline:
            if not await self._is_generating_dom():
                break
            await asyncio.sleep(0.35)

        composer = await self._locate_composer_input()
        await composer.click()
        await composer.fill(text)

        await asyncio.sleep(0.25)

        submit_deadline = time.monotonic() + 10.0
        attempt = 0
        while time.monotonic() < submit_deadline:
            attempt += 1
            clicked = await self._click_send_button_dom()
            if not clicked or attempt >= 2:
                try:
                    if await composer.count() > 0 and await composer.is_visible():
                        await composer.focus()
                    await self._page.keyboard.press("Enter")
                except Exception:
                    pass

            await asyncio.sleep(0.45)

            if self._active_turn and self._active_turn.started_event.is_set():
                return
            if await self._get_input_value_length() == 0:
                return
            if await self._is_generating_dom():
                return

            await asyncio.sleep(0.35)

    async def _is_generating_dom(self) -> bool:
        if not self._is_page_alive() or self._page is None:
            return False
        try:
            return bool(
                await self._page.evaluate(
                    """() => {
                        if (document.querySelector('button#stop-button, [data-testid="stop-button"]')) {
                            return true;
                        }
                        const buttons = Array.from(document.querySelectorAll('button, div[role="button"]'));
                        for (const b of buttons) {
                            const aria = (b.getAttribute('aria-label') || '').toLowerCase();
                            const title = (b.getAttribute('title') || '').toLowerCase();
                            const txt = (b.textContent || '').toLowerCase();
                            if (
                                aria.includes('stop') ||
                                title.includes('stop') ||
                                txt.includes('stop generating') ||
                                txt.includes('توقف') ||
                                txt.includes('停止')
                            ) {
                                return true;
                            }
                        }
                        if (document.querySelector('[class*="typing-cursor"], [class*="blinking-cursor"]')) {
                            return true;
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            return False

    async def _get_assistant_messages_dom(self) -> List[Dict[str, Any]]:
        """
        Extracts Z.ai assistant messages from the DOM as clean Markdown, separating
        reasoning/thinking `<details>` blocks from the final answer body.
        """
        if not self._is_page_alive() or self._page is None:
            return []
        try:
            items = await self._page.evaluate(
                """() => {
                    function nodeToMarkdown(node) {
                        if (!node) return '';
                        if (node.nodeType === Node.TEXT_NODE) {
                            return node.nodeValue || '';
                        }
                        if (node.nodeType !== Node.ELEMENT_NODE) return '';

                        const tag = node.tagName.toLowerCase();
                        const cls = String(node.className || '').toLowerCase();

                        if (
                            tag === 'details' && (node.getAttribute('type') === 'reasoning' || (node.textContent || '').toLowerCase().includes('thought')) ||
                            cls.includes('thinking') ||
                            cls.includes('reasoning') ||
                            cls.includes('code-header') ||
                            cls.includes('code-block-header') ||
                            tag === 'button' ||
                            tag === 'svg' ||
                            tag === 'style' ||
                            tag === 'script'
                        ) {
                            return '';
                        }

                        if (cls.includes('code-block') || tag === 'pre') {
                            let lang = '';
                            const langEl = node.querySelector('[class*="lang"], [class*="code-header"] span');
                            if (langEl) {
                                const rawLang = (langEl.textContent || '').trim().toLowerCase();
                                if (rawLang && rawLang.length < 24 && !rawLang.includes('copy') && !rawLang.includes('run')) {
                                    lang = rawLang.split(/\\s+/)[0];
                                }
                            }
                            const codeEl = tag === 'pre'
                                ? (node.querySelector('code') || node)
                                : (node.querySelector('pre code') || node.querySelector('pre') || node.querySelector('code'));
                            if (codeEl) {
                                if (!lang && codeEl.className) {
                                    const m = String(codeEl.className).match(/language-([a-zA-Z0-9_+-]+)/);
                                    if (m) lang = m[1];
                                }
                                const codeText = (codeEl.innerText || codeEl.textContent || '').replace(/\\n$/, '');
                                return '\\n\\n```' + lang + '\\n' + codeText + '\\n```\\n\\n';
                            }
                        }

                        const childrenMd = Array.from(node.childNodes).map(nodeToMarkdown).join('');

                        switch (tag) {
                            case 'h1': return '\\n\\n# ' + childrenMd.trim() + '\\n\\n';
                            case 'h2': return '\\n\\n## ' + childrenMd.trim() + '\\n\\n';
                            case 'h3': return '\\n\\n### ' + childrenMd.trim() + '\\n\\n';
                            case 'h4': return '\\n\\n#### ' + childrenMd.trim() + '\\n\\n';
                            case 'h5': return '\\n\\n##### ' + childrenMd.trim() + '\\n\\n';
                            case 'h6': return '\\n\\n###### ' + childrenMd.trim() + '\\n\\n';
                            case 'p': return '\\n\\n' + childrenMd.trim() + '\\n\\n';
                            case 'br': return '\\n';
                            case 'hr': return '\\n\\n---\\n\\n';
                            case 'strong':
                            case 'b': return childrenMd.trim() ? '**' + childrenMd + '**' : '';
                            case 'em':
                            case 'i': return childrenMd.trim() ? '*' + childrenMd + '*' : '';
                            case 'code': return '`' + (node.textContent || '') + '`';
                            case 'li': return '- ' + childrenMd.trim().replace(/\\n+/g, '\\n  ') + '\\n';
                            case 'ul':
                            case 'ol': return '\\n' + childrenMd + '\\n';
                            case 'blockquote':
                                return '\\n\\n' + childrenMd.trim().split('\\n').map(l => '> ' + l).join('\\n') + '\\n\\n';
                            case 'a': {
                                const href = node.getAttribute('href') || '';
                                return href ? '[' + childrenMd.trim() + '](' + href + ')' : childrenMd;
                            }
                            default:
                                return childrenMd;
                        }
                    }

                    const selectors = [
                        '.chat-assistant .markdown-prose',
                        '.response-message-content',
                        '[data-role="assistant"] .markdown-prose',
                        '[data-role="assistant"] .prose',
                        '[id^="message-"] .markdown-prose',
                        '.chat-assistant .prose',
                        '.markdown-prose'
                    ];

                    let mdEls = [];
                    for (const sel of selectors) {
                        const found = Array.from(document.querySelectorAll(sel)).filter(
                            (el) => !el.parentElement || !el.parentElement.closest(sel)
                        );
                        if (found.length > 0) {
                            mdEls = found;
                            break;
                        }
                    }

                    const out = [];
                    for (let i = 0; i < mdEls.length; i++) {
                        const md = mdEls[i];
                        let wrapper = md.closest('[data-message-id], [id^="message-"], .chat-assistant, .response-message-container') || md.parentElement || md;
                        const msgId = wrapper.getAttribute ? (wrapper.getAttribute('data-message-id') || wrapper.getAttribute('id') || null) : null;

                        const thinkEl = wrapper.querySelector('details[type="reasoning"], [class*="thinking-content"], [class*="think-content"], [class*="reasoning"]');
                        const thinking = thinkEl ? thinkEl.innerText.trim() : '';

                        const rawMd = nodeToMarkdown(md).replace(/\\n{3,}/g, '\\n\\n').trim();
                        const content = rawMd || md.innerText.trim();

                        let completed = false;
                        if (wrapper.querySelector('[aria-label*="Copy" i], [aria-label*="Regenerate" i], .buttons')) {
                            completed = true;
                        }
                        if (!completed) {
                            const ownButtons = Array.from(wrapper.querySelectorAll('div[role="button"], button')).filter((b) => {
                                if (md.contains(b)) return false;
                                const r = b.getBoundingClientRect();
                                return r.width >= 14 && r.width <= 48 && r.height >= 14 && r.height <= 48;
                            });
                            if (ownButtons.length >= 2) {
                                completed = true;
                            }
                        }

                        if (content || thinking) {
                            out.push({ itemKey: msgId || i, content, thinking, completed });
                        }
                    }
                    return out;
                }"""
            )
            return items if isinstance(items, list) else []
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Core Send & Stream Pipeline
    # ------------------------------------------------------------------
    async def send_message(
        self,
        text: str,
        *,
        session_id: Optional[str] = None,
        new_chat: bool = False,
        attachments: Optional[List[Attachment]] = None,
        on_chunk: Optional[ChunkCallback] = None,
        timeout: float = 180.0,
    ) -> ChatResponse:
        if not text or not text.strip():
            return ChatResponse(success=False, error="Message text cannot be empty.")

        async with self._send_lock:
            if not self._is_page_alive() or self._page is None:
                return ChatResponse(
                    success=False,
                    error="Browser is not running. Start the browser first.",
                )

            self._busy = True
            turn = _ZaiActiveTurnState(on_chunk=on_chunk)
            try:
                human_check = await self.check_human_action_needed()
                if human_check["needed"]:
                    reason = human_check["reason"] or "verification_required"
                    err = (
                        "Human verification is required in the Z.ai browser window before continuing."
                        if reason == "verification_required"
                        else "Z.ai session requires login. Open the visible browser window and sign in first."
                    )
                    self._emit_chunk(
                        on_chunk,
                        StreamChunk(
                            chunk_type="human_action_required",
                            delta=err,
                            metadata={
                                "reason": reason,
                                "url": human_check.get("url", ""),
                                "headless": self._headless,
                            },
                        ),
                    )
                    return ChatResponse(
                        success=False,
                        error=err,
                        url=human_check.get("url", ""),
                        metadata={"needs_human_action": True, "reason": reason},
                    )

                if not await self.check_logged_in():
                    err = "Z.ai chat input is not ready or login is required. Open the visible browser window first."
                    self._emit_chunk(
                        on_chunk,
                        StreamChunk(
                            chunk_type="human_action_required",
                            delta=err,
                            metadata={
                                "reason": "login_required",
                                "url": self._page.url or "",
                                "headless": self._headless,
                            },
                        ),
                    )
                    return ChatResponse(
                        success=False,
                        error=err,
                        url=self._page.url or "",
                        metadata={"needs_human_action": True, "reason": "login_required"},
                    )

                if new_chat:
                    await self.open_new_chat()
                elif session_id and not session_id.startswith("session_"):
                    current_sid = self._extract_session_id_from_url(self._page.url or "")
                    if current_sid != session_id:
                        await self.navigate_to_session(session_id)

                prev_dom_messages = await self._get_assistant_messages_dom()
                prev_dom_count = len(prev_dom_messages)
                prev_last_key = prev_dom_messages[-1].get("itemKey") if prev_dom_messages else None
                prev_last_content = prev_dom_messages[-1].get("content", "") if prev_dom_messages else ""

                if attachments:
                    self._emit_chunk(
                        on_chunk,
                        StreamChunk(
                            chunk_type="status",
                            delta=f"attaching {len(attachments)} file(s)",
                        ),
                    )
                    await self._attach_files(attachments)

                self._active_turn = turn
                self._emit_chunk(on_chunk, StreamChunk(chunk_type="status", delta="sending"))
                await self._fill_prompt_and_send(text)
                send_completed_at = time.monotonic()
                turn.last_activity = send_completed_at

                deadline = time.monotonic() + timeout
                dom_last_content = ""
                dom_last_thinking = ""
                dom_last_change = send_completed_at
                used_dom_fallback = False

                while time.monotonic() < deadline:
                    if turn.cancelled:
                        cancel_msg = "Generation cancelled by user."
                        self._emit_chunk(on_chunk, StreamChunk(chunk_type="error", delta=cancel_msg))
                        return ChatResponse(
                            success=False,
                            message=(turn.parser.accumulated_content or dom_last_content).strip(),
                            error=cancel_msg,
                            url=self._page.url or "",
                        )

                    # 1. Primary path: Network SSE stream finished with real content/thinking
                    if turn.finished_event.is_set():
                        has_sse_text = bool(
                            turn.parser.accumulated_content.strip()
                            or turn.parser.accumulated_thinking.strip()
                        )
                        if turn.error and not has_sse_text:
                            self._emit_chunk(on_chunk, StreamChunk(chunk_type="error", delta=turn.error))
                            return ChatResponse(
                                success=False,
                                error=turn.error,
                                url=self._page.url or "",
                            )
                        if has_sse_text:
                            await asyncio.sleep(0.35)
                            final_url = self._page.url or ""
                            final_sid = (
                                self._extract_session_id_from_url(final_url)
                                or turn.parser.session_id
                                or session_id
                            )
                            final_content = turn.parser.accumulated_content.strip()
                            final_thinking = turn.parser.accumulated_thinking.strip() or None
                            self._emit_chunk(
                                on_chunk,
                                StreamChunk(
                                    chunk_type="done",
                                    accumulated_content=final_content,
                                    accumulated_thinking=final_thinking or "",
                                    session_id=final_sid,
                                    model=turn.parser.model,
                                    metadata={"source": "network-stream", "url": final_url},
                                ),
                            )
                            return ChatResponse(
                                success=True,
                                message=final_content,
                                thinking=final_thinking,
                                session_id=final_sid,
                                url=final_url,
                                model=turn.parser.model,
                                source="network-stream",
                            )

                    # 2. Secondary path: Automatic live DOM fallback
                    sse_has_output = bool(
                        turn.parser.accumulated_content or turn.parser.accumulated_thinking
                    )
                    dom_fallback_delay = 6.0 if turn.started_event.is_set() else 1.5
                    allow_dom_fallback = (
                        not sse_has_output
                        and (
                            turn.finished_event.is_set()
                            or (time.monotonic() - send_completed_at) > dom_fallback_delay
                        )
                    )
                    if allow_dom_fallback:
                        if turn.started_event.is_set() and not turn.logged_unparsed_sse and turn.sample_raw_sse:
                            turn.logged_unparsed_sse = True
                            print(
                                f"[Z.ai Browser] SSE started ({turn.stream_url}) but parser got 0 chars; "
                                f"switching to live DOM stream. Samples: {turn.sample_raw_sse[:4]}"
                            )

                        dom_msgs = await self._get_assistant_messages_dom()
                        has_new_dom_msg = False
                        if dom_msgs:
                            latest_candidate = dom_msgs[-1]
                            latest_key = latest_candidate.get("itemKey")
                            if len(dom_msgs) > prev_dom_count:
                                has_new_dom_msg = True
                            elif latest_key is not None and prev_last_key is not None and latest_key != prev_last_key:
                                has_new_dom_msg = True
                            elif (
                                latest_candidate.get("content", "")
                                and latest_candidate.get("content", "") != prev_last_content
                            ):
                                has_new_dom_msg = True

                        if has_new_dom_msg:
                            used_dom_fallback = True
                            latest = dom_msgs[-1]
                            cur_think = latest.get("thinking", "")
                            cur_content = latest.get("content", "")

                            if len(cur_think) > len(dom_last_thinking):
                                t_delta = cur_think[len(dom_last_thinking) :]
                                dom_last_thinking = cur_think
                                dom_last_change = time.monotonic()
                                self._emit_chunk(
                                    on_chunk,
                                    StreamChunk(
                                        chunk_type="thinking",
                                        delta=t_delta,
                                        accumulated_content=dom_last_content,
                                        accumulated_thinking=dom_last_thinking,
                                        session_id=self._extract_session_id_from_url(self._page.url or ""),
                                        model=turn.parser.model,
                                    ),
                                )

                            if len(cur_content) > len(dom_last_content):
                                c_delta = cur_content[len(dom_last_content) :]
                                dom_last_content = cur_content
                                dom_last_change = time.monotonic()
                                self._emit_chunk(
                                    on_chunk,
                                    StreamChunk(
                                        chunk_type="content",
                                        delta=c_delta,
                                        accumulated_content=dom_last_content,
                                        accumulated_thinking=dom_last_thinking,
                                        session_id=self._extract_session_id_from_url(self._page.url or ""),
                                        model=turn.parser.model,
                                    ),
                                )

                            generating = await self._is_generating_dom()
                            dom_completed_signal = bool(latest.get("completed", False))
                            quiet_seconds = time.monotonic() - dom_last_change
                            is_truly_finished = (
                                (dom_last_content or dom_last_thinking)
                                and not generating
                                and (
                                    (dom_completed_signal and quiet_seconds >= 1.0)
                                    or quiet_seconds >= 4.0
                                )
                            )
                            if is_truly_finished:
                                final_url = self._page.url or ""
                                final_sid = self._extract_session_id_from_url(final_url) or session_id
                                self._emit_chunk(
                                    on_chunk,
                                    StreamChunk(
                                        chunk_type="done",
                                        accumulated_content=dom_last_content,
                                        accumulated_thinking=dom_last_thinking,
                                        session_id=final_sid,
                                        model=turn.parser.model,
                                        metadata={"source": "dom-fallback", "url": final_url},
                                    ),
                                )
                                return ChatResponse(
                                    success=True,
                                    message=dom_last_content,
                                    thinking=dom_last_thinking or None,
                                    session_id=final_sid,
                                    url=final_url,
                                    model=turn.parser.model,
                                    source="dom-fallback",
                                )

                    # Check passively if login wall or captcha appeared mid-turn
                    if not turn.started_event.is_set() and (time.monotonic() - send_completed_at) > 1.5:
                        mid_check = await self.check_human_action_needed()
                        if mid_check["needed"]:
                            reason = mid_check["reason"] or "verification_required"
                            err = (
                                "Login is required in the Z.ai browser window. Switch to visible mode and sign in."
                                if reason == "login_required"
                                else "Human verification is required in the Z.ai browser window. Switch to visible mode to complete it."
                            )
                            self._emit_chunk(
                                on_chunk,
                                StreamChunk(
                                    chunk_type="human_action_required",
                                    delta=err,
                                    metadata={
                                        "reason": reason,
                                        "url": mid_check.get("url", ""),
                                        "headless": self._headless,
                                    },
                                ),
                            )
                            return ChatResponse(
                                success=False,
                                error=err,
                                url=mid_check.get("url", ""),
                                metadata={"needs_human_action": True, "reason": reason},
                            )

                    await asyncio.sleep(0.2)

                partial_content = (
                    turn.parser.accumulated_content.strip()
                    if not used_dom_fallback
                    else dom_last_content.strip()
                )
                err_msg = f"Timed out waiting for Z.ai response after {timeout:.0f}s."
                self._emit_chunk(on_chunk, StreamChunk(chunk_type="error", delta=err_msg))
                return ChatResponse(
                    success=False,
                    message=partial_content,
                    error=err_msg,
                    url=self._page.url or "",
                )
            except Exception as exc:
                self._last_error = str(exc)
                self._emit_chunk(on_chunk, StreamChunk(chunk_type="error", delta=str(exc)))
                return ChatResponse(
                    success=False,
                    error=str(exc),
                    url=self._page.url if self._is_page_alive() and self._page else "",
                )
            finally:
                self._active_turn = None
                self._busy = False

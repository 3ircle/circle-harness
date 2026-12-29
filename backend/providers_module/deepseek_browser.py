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
from .sse_parser import DeepSeekSSEParser


SESSION_URL_RE = re.compile(r"/a/chat/s/([a-zA-Z0-9_\-]+)")


def _resolve_hook_script_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "providers_module" / "scripts" / "deepseek_stream_hook.js"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "scripts" / "deepseek_stream_hook.js"


HOOK_SCRIPT_PATH = _resolve_hook_script_path()


@dataclass
class _ActiveTurnState:
    parser: DeepSeekSSEParser = field(default_factory=DeepSeekSSEParser)
    started_event: asyncio.Event = field(default_factory=asyncio.Event)
    finished_event: asyncio.Event = field(default_factory=asyncio.Event)
    on_chunk: Optional[ChunkCallback] = None
    error: Optional[str] = None
    cancelled: bool = False
    stream_url: str = ""
    sample_raw_sse: List[str] = field(default_factory=list)
    logged_unparsed_sse: bool = False
    last_activity: float = field(default_factory=time.monotonic)


class DeepSeekBrowserProvider(BaseChatProvider):
    """
    Playwright-powered browser automation provider for chat.deepseek.com.

    Key design features:
    - Persistent Chrome/Chromium user profile so login cookies survive restarts.
    - Seamless toggle between visible mode (headless=False, for first-time login /
      human verification) and headless mode (headless=True, for background runs).
    - Real-time SSE token & reasoning streaming via page-level fetch hook
      (context.add_init_script + context.expose_binding).
    - Automatic DOM extraction fallback if the site alters its SSE endpoint/schema.
    """

    provider_name = "deepseek"

    def __init__(
        self,
        *,
        base_url: str = "https://chat.deepseek.com",
        profile_dir: Optional[str] = None,
        browser_channel: Optional[str] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        data_root = Path(os.environ.get("CIRCLE_DATA_DIR", "").strip() or Path(__file__).resolve().parent.parent)
        default_profile = data_root / ".circle_browser" / "deepseek_profile"
        env_profile = os.environ.get("CIRCLE_BROWSER_PROFILE_DIR", "").strip()
        self.profile_dir = Path(profile_dir or env_profile or default_profile).resolve()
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
        self._active_turn: Optional[_ActiveTurnState] = None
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
        match = SESSION_URL_RE.search(url)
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
                print(f"[SSE DEBUG] stream_start url={turn.stream_url}")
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
                print(f"[SSE DEBUG] event={sse_event!r} data={str(raw)[:220]}")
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

        # Try requested channel first, otherwise prefer real installed Chrome/Edge, then bundled Chromium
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
            f"Failed to launch Chromium/Chrome via Playwright. Last error: {last_exc}"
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
            # Already running in requested mode
            if self._is_page_alive() and self._headless == headless:
                return await self.get_status(check_auth=True)

            # Restart cleanly if switching headless <-> visible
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

                # Expose live JS -> Python stream binding and inject fetch interceptor across all pages
                await self._context.expose_binding("__circleStreamEvent", self._on_js_stream_event)
                hook_source = HOOK_SCRIPT_PATH.read_text(encoding="utf-8")
                await self._context.add_init_script(script=hook_source)

                pages = self._context.pages
                self._page = pages[0] if pages else await self._context.new_page()

                # Navigate to DeepSeek (or configured base_url)
                current = self._page.url or ""
                if not current.startswith(self.base_url):
                    await self._page.goto(self.base_url, wait_until="domcontentloaded", timeout=45000)
                else:
                    # Restored tabs in persistent profiles already loaded before add_init_script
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
        Passively detects whether the current web page requires user interaction
        (such as login or human verification) so the desktop UI can prompt the user
        to open the visible browser window and complete it manually.
        """
        if not self._is_page_alive() or self._page is None:
            return {"needed": False, "reason": None, "url": ""}

        try:
            url = self._page.url or ""
            lower_url = url.lower()
            if "/sign_in" in lower_url or "/login" in lower_url or "/auth" in lower_url:
                return {"needed": True, "reason": "login_required", "url": url}

            state = await self._page.evaluate(
                """() => {
                    if (document.querySelector('input[type="password"]')) {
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
                        '[class*="captcha-modal"]',
                        '[id*="challenge-running"]'
                    ];
                    for (const sel of challengeSelectors) {
                        const el = document.querySelector(sel);
                        if (el) {
                            const rect = el.getBoundingClientRect();
                            if (rect.width > 10 && rect.height > 10) {
                                return 'verification_required';
                            }
                        }
                    }
                    const title = (document.title || '').toLowerCase();
                    if (title.includes('just a moment') || title.includes('attention required')) {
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
            if "/sign_in" in url or "/login" in url or "/auth" in url:
                return False

            result = await self._page.evaluate(
                """() => {
                    const hasPassword = Boolean(document.querySelector('input[type="password"]'));
                    if (hasPassword) return false;

                    const textareas = Array.from(document.querySelectorAll('textarea, [contenteditable="true"]'));
                    const visibleInput = textareas.some(el => {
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

        # Prefer navigating directly to base_url (cleanest and doesn't rely on sidebar button CSS)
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

        target_url = f"{self.base_url}/a/chat/s/{clean_id}"
        if (self._page.url or "").rstrip("/") != target_url.rstrip("/"):
            await self._page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            await self._wait_for_chat_input(timeout=15.0)

        url = self._page.url or target_url
        return {
            "url": url,
            "session_id": self._extract_session_id_from_url(url) or clean_id,
        }

    async def stop_generation(self) -> bool:
        # Immediately signal any active send_message() wait loop to abort and release _send_lock
        if self._active_turn is not None:
            self._active_turn.cancelled = True
            self._active_turn.finished_event.set()

        if not self._is_page_alive() or self._page is None:
            return False

        try:
            clicked = await self._page.evaluate(
                """() => {
                    const buttons = Array.from(document.querySelectorAll('button, div[role="button"]'));
                    for (const b of buttons) {
                        const aria = (b.getAttribute('aria-label') || '').toLowerCase();
                        const txt = (b.textContent || '').toLowerCase();
                        if (aria.includes('stop') || txt.includes('stop') || txt.includes('توقف') || txt.includes('停止') || b.querySelector('svg rect')) {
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
    async def _wait_for_chat_input(self, timeout: float = 15.0) -> None:
        assert self._page is not None
        locator = self._page.locator('textarea, [contenteditable="true"]').first
        await locator.wait_for(state="visible", timeout=int(timeout * 1000))

    async def _attach_files(self, attachments: List[Attachment]) -> None:
        if not attachments or self._page is None:
            return

        file_input = self._page.locator('input[type="file"]').first
        count = await file_input.count()
        if count == 0:
            raise RuntimeError("No file upload input found on the chat page.")

        payloads = [
            {
                "name": att.filename,
                "mimeType": att.mime_type,
                "buffer": att.to_bytes(),
            }
            for att in attachments
        ]
        await file_input.set_input_files(payloads)

        # Actively wait for DeepSeek frontend to finish uploading/parsing attached files
        # (up to 12s) instead of a fixed 1s sleep so the Send button is enabled when we submit.
        await asyncio.sleep(0.8)
        upload_deadline = time.monotonic() + 12.0
        while time.monotonic() < upload_deadline:
            still_uploading = await self._page.evaluate(
                """() => {
                    const loadingHints = document.querySelectorAll(
                        '[class*="uploading"], [class*="loading"], [class*="spinner"], [class*="progress"]'
                    );
                    for (const el of loadingHints) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 4 && rect.height > 4 && rect.top > window.innerHeight * 0.35) {
                            return true;
                        }
                    }
                    const bodyText = (document.body.innerText || '').toLowerCase();
                    if (bodyText.includes('parsing') || bodyText.includes('uploading')) {
                        return true;
                    }
                    return false;
                }"""
            )
            if not still_uploading:
                break
            await asyncio.sleep(0.4)
        await asyncio.sleep(0.4)

    async def _get_input_value_length(self) -> int:
        if not self._is_page_alive() or self._page is None:
            return 0
        try:
            return int(
                await self._page.evaluate(
                    """() => {
                        const ta = document.querySelector('textarea');
                        if (ta) return (ta.value || '').trim().length;
                        const ed = document.querySelector('[contenteditable="true"]');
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
                        (el.className && String(el.className).includes('disabled'));

                    // Strategy 1: DeepSeek's exact primary circular Send button
                    const dsPrimaryBtns = Array.from(
                        document.querySelectorAll('div[role="button"].ds-button--primary.ds-button--filled.ds-button--circle, button.ds-button--primary.ds-button--circle')
                    );
                    for (const btn of dsPrimaryBtns) {
                        if (!isDisabled(btn)) {
                            btn.click();
                            return true;
                        }
                    }

                    const buttons = Array.from(document.querySelectorAll('button, div[role="button"]'));

                    // Strategy 2: Explicit send label/title/testid
                    for (const btn of buttons) {
                        if (isDisabled(btn)) continue;
                        const aria = (btn.getAttribute('aria-label') || '').toLowerCase();
                        const title = (btn.getAttribute('title') || '').toLowerCase();
                        const testId = (btn.getAttribute('data-testid') || '').toLowerCase();
                        if (aria.includes('send') || title.includes('send') || testId.includes('send') || aria.includes('ارسال')) {
                            btn.click();
                            return true;
                        }
                    }

                    // Strategy 2: DeepSeek's input box Send icon button (rightmost enabled SVG button inside composer)
                    const inputEl = document.querySelector('textarea, [contenteditable="true"]');
                    if (inputEl) {
                        let container = inputEl.parentElement;
                        for (let depth = 0; depth < 6 && container; depth++) {
                            const candidates = Array.from(
                                container.querySelectorAll('button, div[role="button"]')
                            ).filter((b) => {
                                if (isDisabled(b)) return false;
                                if (b.querySelector('input[type="file"]')) return false;
                                const txt = (b.textContent || '').trim().toLowerCase();
                                if (txt.includes('deepthink') || txt.includes('search') || txt.length > 12) return false;
                                const rect = b.getBoundingClientRect();
                                return rect.width >= 20 && rect.width <= 56 && rect.height >= 20 && rect.height <= 56 && Boolean(b.querySelector('svg'));
                            });
                            if (candidates.length > 0) {
                                // Rightmost button in the composer action row is the Send button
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

        # Wait briefly if a previous generation is still winding down before submitting
        wait_idle_deadline = time.monotonic() + 10.0
        while time.monotonic() < wait_idle_deadline:
            if not await self._is_generating_dom():
                break
            await asyncio.sleep(0.35)

        textarea = self._page.locator("textarea").first
        if await textarea.count() > 0 and await textarea.is_visible():
            await textarea.click()
            await textarea.fill(text)
        else:
            editable = self._page.locator('[contenteditable="true"]').first
            await editable.click()
            await editable.fill(text)

        await asyncio.sleep(0.25)

        # Verified submit loop: retry clicking Send / pressing Enter until the input clears or stream starts
        submit_deadline = time.monotonic() + 10.0
        attempt = 0
        while time.monotonic() < submit_deadline:
            attempt += 1
            clicked = await self._click_send_button_dom()
            if not clicked or attempt >= 2:
                try:
                    if await textarea.count() > 0 and await textarea.is_visible():
                        await textarea.focus()
                    await self._page.keyboard.press("Enter")
                except Exception:
                    pass

            await asyncio.sleep(0.45)

            # Verify submission succeeded: SSE started, generating started, or input cleared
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
                        const buttons = Array.from(document.querySelectorAll('button, div[role="button"]'));
                        for (const b of buttons) {
                            const aria = (b.getAttribute('aria-label') || '').toLowerCase();
                            const txt = (b.textContent || '').toLowerCase();
                            if (aria.includes('stop') || txt.includes('stop') || txt.includes('توقف') || txt.includes('停止')) {
                                return true;
                            }
                            // Ignore <rect> inside <clipPath>/<defs> (Lottie icons)
                            const directRect = b.querySelector('svg > rect, svg > g > rect');
                            if (directRect && !directRect.closest('clipPath, defs')) {
                                return true;
                            }
                        }
                        if (document.querySelector('.ds-cursor, [class*="ds-cursor"], [class*="blinking-cursor"]')) {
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
        Extracts assistant messages from the DOM as proper Markdown (preserving headings,
        paragraphs, lists, and clean fenced code blocks without DeepSeek's Copy/Download UI labels)
        along with a `completed` signal based on the message action toolbar.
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

                        // Skip thinking containers & UI action chrome
                        if (
                            cls.includes('ds-think') ||
                            cls.includes('reasoning') ||
                            cls.includes('md-code-block-banner') ||
                            cls.includes('code-block-banner') ||
                            cls.includes('code-header') ||
                            tag === 'button' ||
                            tag === 'svg' ||
                            tag === 'style' ||
                            tag === 'script'
                        ) {
                            return '';
                        }

                        // Code blocks (DeepSeek wraps <pre> inside .md-code-block with .md-code-block-banner-wrap)
                        if (cls.includes('md-code-block') || tag === 'pre') {
                            let lang = '';
                            const langEl = node.querySelector('[class*="info-string"], [class*="lang"], .md-code-block-banner span, .d813de27');
                            if (langEl) {
                                const rawLang = (langEl.textContent || '').trim().toLowerCase();
                                if (rawLang && rawLang.length < 24 && !rawLang.includes('copy') && !rawLang.includes('download')) {
                                    lang = rawLang.split(/\\s+/)[0];
                                }
                            }
                            const codeEl = tag === 'pre' ? (node.querySelector('code') || node) : (node.querySelector('pre code') || node.querySelector('pre') || node.querySelector('code'));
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

                    // Select top-level .ds-markdown elements directly (each represents one assistant response).
                    // Never group via .closest('[class*="message"]') because the shared list container often
                    // has "message" in its class name, which would collapse all responses into 1!
                    let mdEls = Array.from(document.querySelectorAll('.ds-markdown')).filter(
                        (el) => !el.parentElement || !el.parentElement.closest('.ds-markdown')
                    );
                    if (mdEls.length === 0) {
                        mdEls = Array.from(
                            document.querySelectorAll('[class*="ds-markdown"], [data-role="assistant"], [class*="assistant-message"]')
                        ).filter((el) => !el.parentElement || !el.parentElement.closest('[class*="ds-markdown"]'));
                    }

                    const out = [];
                    for (const md of mdEls) {
                        // Prefer DeepSeek's exact virtual-list item wrapper when present, otherwise
                        // walk up while the ancestor exclusively contains this single .ds-markdown.
                        let wrapper = md.closest('[data-virtual-list-item-key]');
                        if (!wrapper) {
                            wrapper = md;
                            let cur = md.parentElement;
                            for (let depth = 0; depth < 5 && cur && cur !== document.body; depth++) {
                                const nestedCount = cur.querySelectorAll('.ds-markdown').length;
                                if (nestedCount === 1) {
                                    wrapper = cur;
                                    cur = cur.parentElement;
                                } else {
                                    break;
                                }
                            }
                        }

                        const rawKey = wrapper.getAttribute ? wrapper.getAttribute('data-virtual-list-item-key') : null;
                        const itemKey = rawKey !== null && /^-?\\d+$/.test(rawKey.trim()) ? parseInt(rawKey.trim(), 10) : null;

                        const thinkEl = wrapper.querySelector('[class*="ds-think"], [class*="think"], details, [class*="reasoning"]');
                        const thinking = thinkEl ? thinkEl.innerText.trim() : '';

                        const rawMd = nodeToMarkdown(md).replace(/\\n{3,}/g, '\\n\\n').trim();
                        const content = rawMd || md.innerText.trim();

                        // Check if post-generation action toolbar appeared inside THIS message's wrapper
                        // Note: DeepSeek's toolbar uses <span class="_3ec07d9"> icons + aria-label="Read aloud"/"Usage cost"
                        // (not <svg>!) inside .ds-button--icon elements outside .ds-markdown.
                        let completed = false;
                        if (wrapper.querySelector('[aria-label="Read aloud"], [aria-label="Usage cost"]')) {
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
                            out.push({ itemKey, content, thinking, completed });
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
            turn = _ActiveTurnState(on_chunk=on_chunk)
            try:
                human_check = await self.check_human_action_needed()
                if human_check["needed"]:
                    reason = human_check["reason"] or "verification_required"
                    err = (
                        "Human verification is required in the browser window before continuing."
                        if reason == "verification_required"
                        else "DeepSeek session is not logged in. Open the visible browser window and log in first."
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
                    err = "DeepSeek session is not logged in. Start browser with headless=False and log in first."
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
                prev_keys = [m["itemKey"] for m in prev_dom_messages if m.get("itemKey") is not None]
                prev_max_key = max(prev_keys) if prev_keys else None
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

                # Arm stream listener BEFORE clicking Send so no initial SSE chunks are missed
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
                            # Give DeepSeek SPA a brief moment to update URL to /a/chat/s/<uuid>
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

                    # 2. Secondary path: Automatic live DOM streaming fallback whenever SSE
                    #    has not yielded parsed text yet (whether stream_start fired or not!).
                    #    This guarantees the desktop UI always streams live tokens instead of
                    #    staying blank until stream_end.
                    sse_has_output = bool(
                        turn.parser.accumulated_content or turn.parser.accumulated_thinking
                    )
                    allow_dom_fallback = (
                        not sse_has_output
                        and (
                            turn.finished_event.is_set()
                            or (time.monotonic() - send_completed_at) > 1.5
                        )
                    )
                    if allow_dom_fallback:
                        if turn.started_event.is_set() and not turn.logged_unparsed_sse and turn.sample_raw_sse:
                            turn.logged_unparsed_sse = True
                            print(f"[DeepSeek Browser] SSE started ({turn.stream_url}) but parser got 0 chars; switching to live DOM stream. Samples: {turn.sample_raw_sse[:4]}")
                        dom_msgs = await self._get_assistant_messages_dom()
                        has_new_dom_msg = False
                        if dom_msgs:
                            latest_candidate = dom_msgs[-1]
                            latest_key = latest_candidate.get("itemKey")
                            if latest_key is not None and prev_max_key is not None:
                                has_new_dom_msg = latest_key > prev_max_key
                            elif len(dom_msgs) > prev_dom_count:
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
                                t_delta = cur_think[len(dom_last_thinking):]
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
                                c_delta = cur_content[len(dom_last_content):]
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
                            # Require either explicit completion toolbar + 1.0s stability,
                            # OR a generous 4.0s of total silence while not generating so multi-tool responses never cut off early!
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

                    # Check passively if a verification challenge appeared mid-turn
                    if not turn.started_event.is_set() and (time.monotonic() - send_completed_at) > 1.5:
                        mid_check = await self.check_human_action_needed()
                        if mid_check["needed"]:
                            reason = mid_check["reason"] or "verification_required"
                            err = "Human verification is required in the browser window. Switch to visible mode to complete it."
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

                # Timeout reached
                partial_content = (
                    turn.parser.accumulated_content.strip()
                    if not used_dom_fallback
                    else dom_last_content.strip()
                )
                err_msg = f"Timed out waiting for response after {timeout:.0f}s."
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

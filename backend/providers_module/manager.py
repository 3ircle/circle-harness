import asyncio
import atexit
import queue
import threading
from typing import Any, Callable, Dict, Generator, List, Optional, Type

from .base import Attachment, BaseChatProvider, BrowserStatus, ChatResponse, StreamChunk
from .chatgpt_browser import ChatGPTBrowserProvider
from .deepseek_browser import DeepSeekBrowserProvider
from .qwen_browser import QwenBrowserProvider
from .zai_browser import ZaiBrowserProvider


class ProviderManager:
    """
    Thread-safe singleton coordinator that runs Playwright browser providers on a
    dedicated background asyncio event loop thread.

    Why a dedicated loop thread?
    Playwright's async API is bound to the event loop/thread that started it, whereas
    Django WSGI views and CLI tools execute on arbitrary synchronous threads.
    Dispatching coroutines to one dedicated loop thread keeps browser state rock-solid
    and enables real-time token streaming via thread-safe queues.
    """

    _instance: Optional["ProviderManager"] = None
    _init_lock = threading.Lock()

    _registry: Dict[str, Type[BaseChatProvider]] = {
        "chatgpt": ChatGPTBrowserProvider,
        "deepseek": DeepSeekBrowserProvider,
        "qwen": QwenBrowserProvider,
        "zai": ZaiBrowserProvider,
    }

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="circle-browser-loop",
            daemon=True,
        )
        self._thread.start()
        self._providers: Dict[str, BaseChatProvider] = {}
        self._providers_lock = threading.Lock()
        atexit.register(self.shutdown_all)

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    @classmethod
    def get_instance(cls) -> "ProviderManager":
        if cls._instance is None:
            with cls._init_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def register_provider_class(cls, name: str, provider_cls: Type[BaseChatProvider]) -> None:
        cls._registry[name.lower().strip()] = provider_cls

    @classmethod
    def list_supported_providers(cls) -> List[str]:
        return sorted(cls._registry.keys())

    def get_provider(self, name: str = "deepseek", **init_kwargs) -> BaseChatProvider:
        key = (name or "deepseek").lower().strip()
        if key not in self._registry:
            raise ValueError(
                f"Unknown provider '{name}'. Supported providers: {self.list_supported_providers()}"
            )
        with self._providers_lock:
            if key not in self._providers:
                self._providers[key] = self._registry[key](**init_kwargs)
            return self._providers[key]

    def set_provider_instance(self, name: str, provider: BaseChatProvider) -> None:
        """Replace a provider instance (useful for testing or custom configurations)."""
        key = (name or "deepseek").lower().strip()
        with self._providers_lock:
            self._providers[key] = provider

    def run_coro(self, coro, timeout: Optional[float] = None):
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # ------------------------------------------------------------------
    # Synchronous Convenience API for Django Views & CLI
    # ------------------------------------------------------------------
    def start(self, provider: str = "deepseek", headless: bool = False) -> BrowserStatus:
        p = self.get_provider(provider)
        return self.run_coro(p.start(headless=headless), timeout=90)

    def stop(self, provider: str = "deepseek") -> BrowserStatus:
        p = self.get_provider(provider)
        return self.run_coro(p.stop(), timeout=30)

    def get_status(self, provider: str = "deepseek", check_auth: bool = True) -> BrowserStatus:
        p = self.get_provider(provider)
        return self.run_coro(p.get_status(check_auth=check_auth), timeout=15)

    def open_new_chat(self, provider: str = "deepseek") -> Dict[str, Any]:
        p = self.get_provider(provider)
        return self.run_coro(p.open_new_chat(), timeout=45)

    def navigate_to_session(self, session_id: str, provider: str = "deepseek") -> Dict[str, Any]:
        p = self.get_provider(provider)
        return self.run_coro(p.navigate_to_session(session_id), timeout=45)

    def stop_generation(self, provider: str = "deepseek") -> bool:
        p = self.get_provider(provider)
        return self.run_coro(p.stop_generation(), timeout=15)

    def send_message(
        self,
        text: str,
        *,
        provider: str = "deepseek",
        session_id: Optional[str] = None,
        new_chat: bool = False,
        attachments: Optional[List[Attachment]] = None,
        on_chunk: Optional[Callable[[StreamChunk], None]] = None,
        timeout: float = 180.0,
    ) -> ChatResponse:
        p = self.get_provider(provider)
        return self.run_coro(
            p.send_message(
                text,
                session_id=session_id,
                new_chat=new_chat,
                attachments=attachments,
                on_chunk=on_chunk,
                timeout=timeout,
            ),
            timeout=timeout + 20,
        )

    def stream_message(
        self,
        text: str,
        *,
        provider: str = "deepseek",
        session_id: Optional[str] = None,
        new_chat: bool = False,
        attachments: Optional[List[Attachment]] = None,
        timeout: float = 180.0,
    ) -> Generator[StreamChunk, None, None]:
        """
        Synchronous generator yielding real-time StreamChunk events as tokens arrive
        from the browser engine. Ideal for Django StreamingHttpResponse (SSE) and CLI.
        """
        chunk_queue: "queue.Queue[Optional[StreamChunk]]" = queue.Queue()
        p = self.get_provider(provider)

        def _on_chunk(chunk: StreamChunk) -> None:
            chunk_queue.put(chunk)

        async def _runner():
            try:
                res = await p.send_message(
                    text,
                    session_id=session_id,
                    new_chat=new_chat,
                    attachments=attachments,
                    on_chunk=_on_chunk,
                    timeout=timeout,
                )
                return res
            finally:
                chunk_queue.put(None)

        future = asyncio.run_coroutine_threadsafe(_runner(), self._loop)

        while True:
            try:
                item = chunk_queue.get(timeout=0.5)
            except queue.Empty:
                if future.done():
                    break
                continue

            if item is None:
                break
            yield item

        # Propagate unexpected exceptions if any
        if future.done():
            exc = future.exception()
            if exc is not None:
                yield StreamChunk(chunk_type="error", delta=str(exc))

    def shutdown_all(self) -> None:
        with self._providers_lock:
            providers = list(self._providers.values())
        for p in providers:
            try:
                self.run_coro(p.stop(), timeout=10)
            except Exception:
                pass

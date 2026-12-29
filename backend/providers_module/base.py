from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional


@dataclass
class Attachment:
    """In-memory file attachment to upload to a web chat provider."""
    filename: str
    content: str
    mime_type: str = "text/markdown"

    def to_bytes(self) -> bytes:
        return self.content.encode("utf-8")


@dataclass
class StreamChunk:
    """
    Incremental event emitted during response generation.
    chunk_type: 'status' | 'thinking' | 'content' | 'done' | 'error'
    """
    chunk_type: str
    delta: str = ""
    accumulated_content: str = ""
    accumulated_thinking: str = ""
    session_id: Optional[str] = None
    model: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ChatResponse:
    """Final normalized response returned by any chat provider."""
    success: bool
    message: str = ""
    thinking: Optional[str] = None
    session_id: Optional[str] = None
    url: str = ""
    model: str = ""
    source: str = "network-stream"
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BrowserStatus:
    """Snapshot of the browser provider runtime state."""
    provider: str
    running: bool
    headless: bool = False
    logged_in: bool = False
    busy: bool = False
    needs_human_action: bool = False
    human_action_reason: Optional[str] = None
    current_url: str = ""
    session_id: Optional[str] = None
    profile_dir: str = ""
    browser_channel: str = ""
    last_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


ChunkCallback = Callable[[StreamChunk], None]


class BaseChatProvider(ABC):
    """
    Provider-agnostic contract for chat engines (browser-driven web chats or direct APIs).
    Allows swapping DeepSeek Web, ChatGPT Web, Claude Web, or OpenAI-compatible APIs
    without changing the agent loop or desktop UI.
    """

    provider_name: str = "base"

    @abstractmethod
    async def start(self, headless: bool = False) -> BrowserStatus:
        """Start (or restart in a new headless mode) the underlying provider session."""

    @abstractmethod
    async def stop(self) -> BrowserStatus:
        """Gracefully shut down the provider and persist profile/session state."""

    @abstractmethod
    async def get_status(self, check_auth: bool = True) -> BrowserStatus:
        """Return current provider runtime and authentication status."""

    @abstractmethod
    async def check_logged_in(self) -> bool:
        """Return True if the provider currently has an authenticated chat session."""

    @abstractmethod
    async def open_new_chat(self) -> Dict[str, Any]:
        """Start a fresh conversation thread."""

    @abstractmethod
    async def navigate_to_session(self, session_id: str) -> Dict[str, Any]:
        """Navigate to an existing conversation session by its provider session_id."""

    @abstractmethod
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
        """Send a user/tool prompt and stream/return the assistant's response."""

    @abstractmethod
    async def stop_generation(self) -> bool:
        """Attempt to abort an in-progress generation."""

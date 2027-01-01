import html
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Dict, List

from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _validate_public_http_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("URL cannot be empty.")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Only http:// and https:// URLs are allowed.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL must include a valid hostname.")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ValueError(f"Blocked private/local host: '{host}'.")

    # Resolve host to guard against SSRF into loopback / RFC1918 / link-local / cloud metadata IPs
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve hostname '{host}': {exc}") from exc

    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValueError(f"Blocked non-public IP address ({ip_str}) for host '{host}'.")

    return url


class _ReadableTextExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "iframe", "head"}
    BLOCK_TAGS = {"p", "div", "section", "article", "li", "tr", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "pre"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title = ""
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if t == "title":
            self._in_title = True
        if self._skip_depth == 0 and t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t == "title":
            self._in_title = False
        if self._skip_depth == 0 and t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._skip_depth > 0:
            return
        text = data.strip()
        if text:
            self._parts.append(text + " ")

    def get_text(self) -> str:
        raw = "".join(self._parts)
        raw = re.sub(r"[ \t]+", " ", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


@register_tool
class WebFetchTool(BaseTool):
    name = "web_fetch"
    description = (
        "Fetches a public http/https webpage or text/JSON resource and returns clean readable text "
        "(HTML tags, scripts, and styles stripped). Blocks localhost/private network addresses."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "Public http:// or https:// URL to fetch.",
            },
            "max_chars": {
                "type": "integer",
                "description": "Maximum characters to return (default: 20000, max: 60000).",
            },
            "timeout": {
                "type": "integer",
                "description": "Request timeout in seconds (default: 20, max: 60).",
            },
        },
        "required": ["url"],
    }

    example_call = {
        "tool": "web_fetch",
        "params": {
            "url": "https://docs.python.org/3/library/pathlib.html",
            "max_chars": 15000,
        },
    }

    def execute(self, url: str = "", max_chars: int = 20000, timeout: int = 20, **kwargs) -> ToolResult:
        try:
            safe_url = _validate_public_http_url(url)
        except ValueError as err:
            return ToolResult(success=False, error=str(err))

        safe_max = max(500, min(int(max_chars or 20000), 60000))
        safe_timeout = max(3, min(int(timeout or 20), 60))

        req = urllib.request.Request(
            safe_url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/json,text/plain;q=0.9,*/*;q=0.5",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=safe_timeout) as resp:
                final_url = resp.geturl()
                # Re-validate after redirects
                _validate_public_http_url(final_url)
                content_type = (resp.headers.get("Content-Type") or "").lower()
                raw_bytes = resp.read(2 * 1024 * 1024)  # 2 MB cap
                charset = resp.headers.get_content_charset() or "utf-8"
                decoded = raw_bytes.decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            return ToolResult(success=False, error=f"HTTP {exc.code}: {exc.reason}")
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed to fetch URL: {exc}")

        title = ""
        if "html" in content_type or "<html" in decoded[:500].lower():
            parser = _ReadableTextExtractor()
            parser.feed(decoded)
            title = html.unescape(parser.title).strip()
            body = parser.get_text()
        else:
            body = decoded.strip()

        truncated = len(body) > safe_max
        if truncated:
            body = body[:safe_max] + "\n... (content truncated)"

        return ToolResult(
            success=True,
            output={
                "url": final_url,
                "title": title,
                "content_type": content_type,
                "truncated": truncated,
                "content": body,
            },
        )


def _parse_ddg_html_results(raw_html: str, max_results: int) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    # Match result links from DuckDuckGo HTML endpoint
    link_re = re.compile(
        r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
        re.IGNORECASE | re.DOTALL,
    )
    snippet_re = re.compile(
        r'<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>|<div[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</div>',
        re.IGNORECASE | re.DOTALL,
    )

    def _clean(s: str) -> str:
        s = re.sub(r"<[^>]+>", "", s or "")
        return re.sub(r"\s+", " ", html.unescape(s)).strip()

    snippets = [_clean(m.group(1) or m.group(2) or "") for m in snippet_re.finditer(raw_html)]
    for idx, m in enumerate(link_re.finditer(raw_html)):
        href = html.unescape(m.group(1))
        # Unwrap DuckDuckGo redirect URLs (?uddg=...)
        if "uddg=" in href:
            parsed = urllib.parse.urlparse(href)
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("uddg"):
                href = qs["uddg"][0]
        title = _clean(m.group(2))
        if not title or not href.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "title": title,
                "url": href,
                "snippet": snippets[idx] if idx < len(snippets) else "",
            }
        )
        if len(results) >= max_results:
            break
    return results


@register_tool
class WebSearchTool(BaseTool):
    name = "web_search"
    description = (
        "Searches the public web for documentation, error messages, or technical references "
        "and returns top matching titles, URLs, and snippets."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query string.",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results to return (default: 6, max: 15).",
            },
        },
        "required": ["query"],
    }

    example_call = {
        "tool": "web_search",
        "params": {
            "query": "Django StreamingHttpResponse SSE",
            "max_results": 5,
        },
    }

    def execute(self, query: str = "", max_results: int = 6, **kwargs) -> ToolResult:
        clean_query = (query or "").strip()
        if not clean_query:
            return ToolResult(success=False, error="Search query cannot be empty.")

        safe_limit = max(1, min(int(max_results or 6), 15))
        encoded = urllib.parse.urlencode({"q": clean_query})
        url = f"https://html.duckduckgo.com/html/?{encoded}"

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw_html = resp.read(1024 * 1024).decode("utf-8", errors="replace")
        except Exception as exc:
            return ToolResult(success=False, error=f"Web search request failed: {exc}")

        results = _parse_ddg_html_results(raw_html, safe_limit)
        return ToolResult(
            success=True,
            output={
                "query": clean_query,
                "count": len(results),
                "results": results,
            },
        )

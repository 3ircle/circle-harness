import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from .base import Attachment, StreamChunk
from .deepseek_browser import DeepSeekBrowserProvider
from .manager import ProviderManager
from .sse_parser import DeepSeekSSEParser


class DeepSeekSSEParserTests(SimpleTestCase):
    def test_openai_delta_thinking_and_content(self):
        parser = DeepSeekSSEParser()

        d1 = parser.feed(json.dumps({
            "model": "deepseek-reasoner",
            "session_id": "sess-abc-123",
            "choices": [{"delta": {"reasoning_content": "Let me "}}]
        }))
        self.assertEqual(d1.thinking_delta, "Let me ")
        self.assertEqual(d1.content_delta, "")
        self.assertFalse(d1.done)

        d2 = parser.feed(json.dumps({
            "choices": [{"delta": {"reasoning_content": "think."}}]
        }))
        self.assertEqual(d2.thinking_delta, "think.")

        d3 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "Hello "}}]
        }))
        self.assertEqual(d3.content_delta, "Hello ")

        d4 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "world!"}, "finish_reason": "stop"}]
        }))
        self.assertEqual(d4.content_delta, "world!")
        self.assertTrue(d4.done)

        d5 = parser.feed("[DONE]")
        self.assertTrue(d5.done)
        self.assertEqual(parser.accumulated_thinking, "Let me think.")
        self.assertEqual(parser.accumulated_content, "Hello world!")
        self.assertEqual(parser.model, "deepseek-reasoner")
        self.assertEqual(parser.session_id, "sess-abc-123")

    def test_deepseek_fragment_patch_protocol(self):
        parser = DeepSeekSSEParser()

        # Initial THINK fragment
        d1 = parser.feed(json.dumps({
            "v": {
                "response": {
                    "chat_session_id": "ds-frag-999",
                    "fragments": [{"id": 0, "type": "THINK", "content": "Step 1"}]
                }
            }
        }))
        self.assertEqual(d1.thinking_delta, "Step 1")
        self.assertEqual(parser.session_id, "ds-frag-999")

        # Shorthand string append continues on THINK fragment
        d2 = parser.feed(json.dumps({"v": " -> Step 2"}))
        self.assertEqual(d2.thinking_delta, " -> Step 2")
        self.assertEqual(d2.content_delta, "")

        # Append new RESPONSE fragment
        d3 = parser.feed(json.dumps({
            "p": "response/fragments",
            "o": "APPEND",
            "v": [{"id": 1, "type": "RESPONSE", "content": "Final "}]
        }))
        self.assertEqual(d3.content_delta, "Final ")

        # Shorthand string append now routes to RESPONSE fragment
        d4 = parser.feed(json.dumps({"v": "Answer"}))
        self.assertEqual(d4.content_delta, "Answer")

        # BATCH finish
        d5 = parser.feed(json.dumps({
            "o": "BATCH",
            "v": [{"p": "response/status", "v": "FINISHED"}]
        }))
        self.assertTrue(d5.done)
        self.assertEqual(parser.accumulated_thinking, "Step 1 -> Step 2")
        self.assertEqual(parser.accumulated_content, "Final Answer")

    def test_ignores_malformed_json_and_handles_close_event(self):
        parser = DeepSeekSSEParser()
        d_bad = parser.feed("{not valid json")
        self.assertEqual(d_bad.content_delta, "")
        self.assertFalse(d_bad.done)

        d_close = parser.feed("", event_name="close")
        self.assertTrue(d_close.done)

    def test_deepseek_live_negative_index_and_batch_relative_paths(self):
        parser = DeepSeekSSEParser()

        # Batch under parent path "response" with relative "fragments" + status "WIP"
        d1 = parser.feed(json.dumps({
            "p": "response",
            "o": "BATCH",
            "v": [
                {"p": "fragments", "o": "APPEND", "v": [{"type": "THINK", "content": "Hmm"}]},
                {"p": "status", "o": "SET", "v": "WIP"},
            ]
        }))
        self.assertEqual(d1.thinking_delta, "Hmm")
        self.assertFalse(d1.done)

        # Shorthand carry-forward AFTER status="WIP" must still route to THINK!
        d2 = parser.feed(json.dumps({"v": "..."}))
        self.assertEqual(d2.thinking_delta, "...")

        # Switch to RESPONSE fragment and stream via negative index -1
        d3 = parser.feed(json.dumps({
            "p": "response/fragments",
            "o": "APPEND",
            "v": [{"type": "RESPONSE", "content": ""}]
        }))
        self.assertEqual(d3.content_delta, "")

        d4 = parser.feed(json.dumps({
            "p": "response/fragments/-1/content",
            "o": "APPEND",
            "v": "Hello\n"
        }))
        self.assertEqual(d4.content_delta, "Hello\n")

        d5 = parser.feed(json.dumps({"v": "```json\n{\"tool\": \"list_dir\"}\n```"}))
        self.assertEqual(d5.content_delta, "```json\n{\"tool\": \"list_dir\"}\n```")

        self.assertEqual(parser.accumulated_thinking, "Hmm...")
        self.assertEqual(parser.accumulated_content, "Hello\n```json\n{\"tool\": \"list_dir\"}\n```")


# ----------------------------------------------------------------------
# Local Mock DeepSeek Server for Real Headless Playwright E2E Testing
# ----------------------------------------------------------------------
MOCK_CHAT_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Mock DeepSeek</title></head>
<body>
  <div id="messages" class="chat-messages-list"></div>
  <input id="file-upload" type="file" />
  <div id="attached-info"></div>
  <textarea id="prompt-input" placeholder="Message DeepSeek"></textarea>
  <button id="send-btn" aria-label="Send">Send</button>
  <script>
    let attachedFiles = [];
    document.getElementById('file-upload').addEventListener('change', async (e) => {
      attachedFiles = [];
      for (const f of e.target.files) {
        const text = await f.text();
        attachedFiles.push({ name: f.name, size: text.length });
      }
      document.getElementById('attached-info').textContent = JSON.stringify(attachedFiles);
    });

    document.getElementById('send-btn').addEventListener('click', async () => {
      const ta = document.getElementById('prompt-input');
      const prompt = ta.value;
      ta.value = '';

      if (prompt.includes('DOM_ONLY_MODE')) {
        // Simulate DeepSeek's ds-virtual-list: unmounts older item when new item arrives,
        // keeping DOM count constant while incrementing data-virtual-list-item-key!
        const container = document.getElementById('messages');
        const msgDiv = document.createElement('div');
        msgDiv.className = '_4f9bf79';
        const isSecond = prompt.includes('SECOND');
        msgDiv.setAttribute('data-virtual-list-item-key', isSecond ? '6' : '4');
        if (isSecond && container.children.length > 0) {
          // Simulate virtual scrolling unmounting an earlier message so DOM length stays identical!
          container.removeChild(container.firstElementChild);
        }
        msgDiv.innerHTML = isSecond
          ? '<div class="ds-message"><div class="ds-markdown"><h3>خلاصه فارسی</h3><p>این پاسخ دوم است!</p></div></div>' +
            '<div class="ds-flex"><div aria-label="Read aloud" role="button" class="ds-button" style="width:24px;height:24px"><span></span></div></div>'
          : '<div class="ds-think">DOM thought</div>' +
            '<div class="ds-message"><div class="ds-markdown"><h3>Summary</h3><p>DOM fallback reply!</p>' +
            '<div class="md-code-block"><div class="md-code-block-banner-wrap"><div class="md-code-block-banner"><span class="d813de27">json</span><div role="button">Copy</div><div role="button">Download</div></div></div><pre>{"tool":"list_dir","params":{"path":"."}}</pre></div>' +
            '</div></div>' +
            '<div class="ds-flex"><div aria-label="Read aloud" role="button" class="ds-button" style="width:24px;height:24px"><span></span></div></div>';
        container.appendChild(msgDiv);
        return;
      }

      // Simulate DeepSeek SPA URL update to /a/chat/s/<uuid>
      if (!window.location.pathname.includes('/a/chat/s/')) {
        history.pushState({}, '', '/a/chat/s/mock-session-777');
      }

      const resp = await fetch('/api/v0/chat/completion', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, files: attachedFiles })
      });

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      const msgDiv = document.createElement('div');
      msgDiv.className = 'chat-item';
      const md = document.createElement('div');
      md.className = 'ds-markdown';
      msgDiv.appendChild(md);
      document.getElementById('messages').appendChild(msgDiv);

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        md.textContent += decoder.decode(value, { stream: true });
      }
    });
  </script>
</body>
</html>
"""

MOCK_LOGIN_HTML = """<!doctype html>
<html>
<body>
  <form>
    <input type="email" />
    <input type="password" />
    <button type="submit">Sign In</button>
  </form>
</body>
</html>
"""


class _MockDeepSeekHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Keep test output clean

    def do_GET(self):
        if self.path.startswith("/login"):
            body = MOCK_LOGIN_HTML.encode("utf-8")
        else:
            body = MOCK_CHAT_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.startswith("/api/v0/chat/completion"):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            req_json = json.loads(raw or "{}")
            prompt = req_json.get("prompt", "")
            files = req_json.get("files", [])
            file_note = f" [attached:{files[0]['name']}]" if files else ""

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            chunks = [
                {"model": "deepseek-reasoner", "choices": [{"delta": {"reasoning_content": "Analyzing "}}]},
                {"choices": [{"delta": {"reasoning_content": "request."}}]},
                {"choices": [{"delta": {"content": "Echo: "}}]},
                {"choices": [{"delta": {"content": f"{prompt}{file_note}"}, "finish_reason": "stop"}]},
            ]
            for ch in chunks:
                line = f"data: {json.dumps(ch)}\n\n".encode("utf-8")
                self.wfile.write(line)
                self.wfile.flush()
                time.sleep(0.05)

            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        self.send_response(404)
        self.end_headers()


class DeepSeekBrowserE2ETests(SimpleTestCase):
    """
    Real end-to-end headless Playwright tests verifying:
    - Persistent Chrome/Chromium launch & clean shutdown
    - Real-time SSE interception via add_init_script + expose_binding
    - File attachment upload via input[type="file"]
    - Session UUID capture from SPA URL update
    - Automatic DOM extraction fallback
    - Django REST & StreamingHttpResponse (/browser/*) endpoints
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockDeepSeekHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.tmpdir = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmpdir.cleanup()
        super().tearDownClass()

    def test_real_headless_browser_streaming_attachment_and_api(self):
        profile_path = str(Path(self.tmpdir.name) / "profile_e2e")
        mgr = ProviderManager.get_instance()
        provider = DeepSeekBrowserProvider(
            base_url=self.base_url,
            profile_dir=profile_path,
        )
        mgr.set_provider_instance("deepseek", provider)

        client = APIClient()
        try:
            # 1. Status before start
            r_pre = client.get("/browser/status/")
            self.assertEqual(r_pre.status_code, 200)
            self.assertFalse(r_pre.json()["running"])

            # 2. Start in headless mode via API
            r_start = client.post("/browser/start/", {"headless": True}, format="json")
            self.assertEqual(r_start.status_code, 200, r_start.content)
            start_data = r_start.json()
            self.assertTrue(start_data["running"])
            self.assertTrue(start_data["headless"])
            self.assertTrue(start_data["logged_in"])

            # 3. Send message + file attachment with live SSE streaming via /browser/send/
            r_stream = client.post(
                "/browser/send/",
                {
                    "message": "Hello Circle",
                    "stream": True,
                    "attachments": [
                        {
                            "filename": "system_prompt.md",
                            "content": "# Circle System Prompt",
                            "mime_type": "text/markdown",
                        }
                    ],
                },
                format="json",
            )
            self.assertEqual(r_stream.status_code, 200)
            self.assertIn("text/event-stream", r_stream["Content-Type"])

            raw_stream = b"".join(r_stream.streaming_content).decode("utf-8")
            events = []
            for block in raw_stream.strip().split("\n\n"):
                for line in block.splitlines():
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))

            thinking_deltas = [e["delta"] for e in events if e["chunk_type"] == "thinking"]
            content_deltas = [e["delta"] for e in events if e["chunk_type"] == "content"]
            done_events = [e for e in events if e["chunk_type"] == "done"]

            self.assertEqual("".join(thinking_deltas), "Analyzing request.")
            self.assertEqual("".join(content_deltas), "Echo: Hello Circle [attached:system_prompt.md]")
            self.assertEqual(len(done_events), 1)
            self.assertEqual(done_events[0]["session_id"], "mock-session-777")
            self.assertEqual(done_events[0]["metadata"]["source"], "network-stream")

            # 4. Non-streaming JSON API send on DOM fallback path
            r_dom = client.post(
                "/browser/send/",
                {"message": "DOM_ONLY_MODE test", "stream": False},
                format="json",
            )
            self.assertEqual(r_dom.status_code, 200, r_dom.content)
            dom_data = r_dom.json()
            self.assertTrue(dom_data["success"])
            self.assertEqual(dom_data["source"], "dom-fallback")
            self.assertIn("### Summary", dom_data["message"])
            self.assertIn("DOM fallback reply!", dom_data["message"])
            self.assertIn('```json', dom_data["message"])
            self.assertNotIn("CopyDownload", dom_data["message"])
            self.assertEqual(dom_data["thinking"], "DOM thought")

            # 4b. Second consecutive DOM-fallback message inside the same .chat-messages-list container!
            r_dom2 = client.post(
                "/browser/send/",
                {"message": "DOM_ONLY_MODE SECOND", "stream": False},
                format="json",
            )
            self.assertEqual(r_dom2.status_code, 200, r_dom2.content)
            dom_data2 = r_dom2.json()
            self.assertTrue(dom_data2["success"])
            self.assertIn("### خلاصه فارسی", dom_data2["message"])
            self.assertIn("این پاسخ دوم است!", dom_data2["message"])

            # 5. Stop browser cleanly
            r_stop = client.post("/browser/stop/", {}, format="json")
            self.assertEqual(r_stop.status_code, 200)
            self.assertFalse(r_stop.json()["running"])
            self.assertTrue(Path(profile_path).exists())
        finally:
            mgr.stop(provider="deepseek")

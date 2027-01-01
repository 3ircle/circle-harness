import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from .base import Attachment, StreamChunk
from .chatgpt_browser import ChatGPTBrowserProvider
from .chatgpt_sse_parser import ChatGPTSSEParser
from .deepseek_browser import DeepSeekBrowserProvider
from .manager import ProviderManager
from .qwen_browser import QwenBrowserProvider
from .qwen_sse_parser import QwenSSEParser
from .sse_parser import DeepSeekSSEParser
from .zai_browser import ZaiBrowserProvider
from .zai_sse_parser import ZaiSSEParser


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


class QwenSSEParserTests(SimpleTestCase):
    def test_qwen_v2_response_created_and_phase_streaming(self):
        parser = QwenSSEParser()

        d0 = parser.feed(json.dumps({
            "response.created": {"chat_id": "qwen-chat-101", "response_id": "resp-1", "model": "qwen3-max"}
        }))
        self.assertEqual(parser.session_id, "qwen-chat-101")
        self.assertEqual(parser.model, "qwen3-max")
        self.assertEqual(d0.content_delta, "")

        # Think phase tokens go to thinking_delta
        d1 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "Step 1: ", "phase": "think", "status": "typing"}}]
        }))
        self.assertEqual(d1.thinking_delta, "Step 1: ")
        self.assertEqual(d1.content_delta, "")

        # thinking_summary extra block also routes to thinking_delta
        d_sum = parser.feed(json.dumps({
            "choices": [{
                "delta": {
                    "content": "",
                    "phase": "thinking_summary",
                    "extra": {
                        "summary_title": {"content": ["Inspect files"]},
                        "summary_thought": {"content": ["Checking structure."]},
                    },
                }
            }]
        }))
        self.assertIn("Inspect files", d_sum.thinking_delta)
        self.assertIn("Checking structure.", d_sum.thinking_delta)

        # Web search phase is ignored
        d_ws = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "searching web...", "phase": "web_search", "status": "typing"}}]
        }))
        self.assertEqual(d_ws.thinking_delta, "")
        self.assertEqual(d_ws.content_delta, "")

        # Answer phase tokens go to content_delta
        d2 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "Final ", "phase": "answer", "status": "typing"}}]
        }))
        self.assertEqual(d2.content_delta, "Final ")

        d3 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "Reply!", "phase": "answer", "status": "finished"}}]
        }))
        self.assertEqual(d3.content_delta, "Reply!")
        self.assertTrue(d3.done)

        self.assertIn("Step 1: ", parser.accumulated_thinking)
        self.assertIn("Inspect files", parser.accumulated_thinking)
        self.assertIn("Checking structure.", parser.accumulated_thinking)
        self.assertEqual(parser.accumulated_content, "Final Reply!")

    def test_qwen_inline_think_tags_across_chunk_boundaries(self):
        parser = QwenSSEParser()

        chunks = [
            "<thi",
            "nk>Hidden ",
            "reason</th",
            "ink>Visible answer",
        ]
        for ch in chunks:
            parser.feed(json.dumps({"choices": [{"delta": {"content": ch}}]}))
        parser.feed("[DONE]")

        self.assertEqual(parser.accumulated_thinking, "Hidden reason")
        self.assertEqual(parser.accumulated_content, "Visible answer")


MOCK_QWEN_CHAT_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Mock Qwen</title></head>
<body>
  <div id="qwen-messages">
    <!-- Simulate Monaco Editor's hidden readonly textarea inside an earlier code block -->
    <div class="monaco-editor">
      <textarea tabindex="-1" readonly="true" aria-hidden="true" class="ime-text-area"></textarea>
    </div>
  </div>
  <div class="mode-select">
    <div class="mode-select-open" role="button" tabindex="0">Plus</div>
    <div id="qwen-menu" style="display:none">
      <div class="qwen-chat-v2-dropdown-menu-item mode-select-common-item">Upload attachment</div>
    </div>
    <input id="filesUpload" type="file" style="display:none" />
  </div>
  <div id="qwen-attached-info"></div>
  <textarea class="message-input-textarea" placeholder="Ask Qwen"></textarea>
  <button class="message-input-right-button-send" aria-label="Send">Send</button>
  <script>
    let attachedFiles = [];
    let uploadArmed = false;
    document.querySelector('.mode-select-open').addEventListener('click', () => {
      document.getElementById('qwen-menu').style.display = 'block';
    });
    document.querySelector('.qwen-chat-v2-dropdown-menu-item').addEventListener('click', () => {
      uploadArmed = true;
      document.getElementById('qwen-menu').style.display = 'none';
      document.getElementById('filesUpload').click();
    });
    document.getElementById('filesUpload').addEventListener('change', async (e) => {
      if (!uploadArmed) return;
      attachedFiles = [];
      for (const f of e.target.files) {
        const text = await f.text();
        attachedFiles.push({ name: f.name, size: text.length });
      }
      document.getElementById('qwen-attached-info').innerHTML =
        attachedFiles.map(f => '<div class="fileitem-file-name"><div class="fileitem-file-name-text">' + f.name + '</div></div>').join('');
    });

    document.querySelector('.message-input-right-button-send').addEventListener('click', async () => {
      const ta = document.querySelector('.message-input-textarea');
      const prompt = ta.value;
      ta.value = '';

      if (prompt.includes('QWEN_DOM_MODE')) {
        const container = document.getElementById('qwen-messages');
        const msg = document.createElement('div');
        msg.className = 'response-message-container';
        msg.setAttribute('data-message-id', 'qmsg-1');
        msg.innerHTML =
          '<div class="phase-think">Qwen DOM thought</div>' +
          '<div class="response-message-content phase-answer"><h3>Qwen Result</h3><p>Works via DOM!</p></div>' +
          '<div class="response-message-footer"><button aria-label="Copy">Copy</button></div>';
        container.appendChild(msg);
        return;
      }

      if (!window.location.pathname.includes('/c/')) {
        history.pushState({}, '', '/c/qwen-session-888');
      }

      const resp = await fetch('/api/v2/chat/completions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, files: attachedFiles })
      });

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      const msg = document.createElement('div');
      msg.className = 'response-message-container';
      const ans = document.createElement('div');
      ans.className = 'response-message-content phase-answer';
      msg.appendChild(ans);
      document.getElementById('qwen-messages').appendChild(msg);

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        ans.textContent += decoder.decode(value, { stream: true });
      }
    });
  </script>
</body>
</html>
"""


class _MockQwenHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        body = MOCK_QWEN_CHAT_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.startswith("/api/v2/chat/completions"):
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
                {"response.created": {"chat_id": "qwen-session-888", "model": "qwen3-coder"}},
                {"choices": [{"delta": {"content": "Thinking ", "phase": "think", "status": "typing"}}]},
                {"choices": [{"delta": {"content": "deeply.", "phase": "think", "status": "finished"}}]},
                {"choices": [{"delta": {"content": "Qwen: ", "phase": "answer", "status": "typing"}}]},
                {"choices": [{"delta": {"content": f"{prompt}{file_note}", "phase": "answer", "status": "finished"}}]},
            ]
            for ch in chunks:
                self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.04)

            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        self.send_response(404)
        self.end_headers()


class QwenBrowserE2ETests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockQwenHandler)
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

    def test_qwen_headless_browser_streaming_attachment_and_dom_fallback(self):
        profile_path = str(Path(self.tmpdir.name) / "qwen_profile_e2e")
        mgr = ProviderManager.get_instance()
        provider = QwenBrowserProvider(
            base_url=self.base_url,
            profile_dir=profile_path,
        )
        mgr.set_provider_instance("qwen", provider)

        client = APIClient()
        try:
            r_pre = client.get("/browser/status/?provider=qwen")
            self.assertEqual(r_pre.status_code, 200)
            self.assertIn("qwen", r_pre.json()["supported_providers"])
            self.assertIn("deepseek", r_pre.json()["supported_providers"])
            self.assertFalse(r_pre.json()["running"])

            r_start = client.post("/browser/start/", {"provider": "qwen", "headless": True}, format="json")
            self.assertEqual(r_start.status_code, 200, r_start.content)
            self.assertTrue(r_start.json()["running"])
            self.assertTrue(r_start.json()["logged_in"])

            r_stream = client.post(
                "/browser/send/",
                {
                    "provider": "qwen",
                    "message": "Hello Qwen",
                    "stream": True,
                    "attachments": [
                        {
                            "filename": "prompt.md",
                            "content": "# Qwen Prompt",
                            "mime_type": "text/markdown",
                        }
                    ],
                },
                format="json",
            )
            self.assertEqual(r_stream.status_code, 200)
            raw_stream = b"".join(r_stream.streaming_content).decode("utf-8")
            events = []
            for block in raw_stream.strip().split("\n\n"):
                for line in block.splitlines():
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))

            thinking = "".join(e["delta"] for e in events if e["chunk_type"] == "thinking")
            content = "".join(e["delta"] for e in events if e["chunk_type"] == "content")
            done_events = [e for e in events if e["chunk_type"] == "done"]

            self.assertEqual(thinking, "Thinking deeply.")
            self.assertEqual(content, "Qwen: Hello Qwen [attached:prompt.md]")
            self.assertEqual(len(done_events), 1)
            self.assertEqual(done_events[0]["session_id"], "qwen-session-888")
            self.assertEqual(done_events[0]["model"], "qwen3-coder")

            # DOM fallback check
            r_dom = client.post(
                "/browser/send/",
                {"provider": "qwen", "message": "QWEN_DOM_MODE check", "stream": False},
                format="json",
            )
            self.assertEqual(r_dom.status_code, 200, r_dom.content)
            dom_data = r_dom.json()
            self.assertTrue(dom_data["success"])
            self.assertEqual(dom_data["source"], "dom-fallback")
            self.assertIn("### Qwen Result", dom_data["message"])
            self.assertIn("Works via DOM!", dom_data["message"])
            self.assertEqual(dom_data["thinking"], "Qwen DOM thought")

            r_stop = client.post("/browser/stop/", {"provider": "qwen"}, format="json")
            self.assertEqual(r_stop.status_code, 200)
            self.assertFalse(r_stop.json()["running"])
        finally:
            mgr.stop(provider="qwen")


class ChatGPTSSEParserTests(SimpleTestCase):
    def test_v1_delta_patch_ignores_user_echo_and_splits_thoughts_and_answer(self):
        parser = ChatGPTSSEParser()

        # Echoed user message must be ignored
        d_user = parser.feed(json.dumps({
            "v": {
                "conversation_id": "cgpt-conv-101",
                "message": {
                    "author": {"role": "user"},
                    "content": {"content_type": "text", "parts": ["User prompt echo"]},
                },
            }
        }))
        self.assertEqual(parser.session_id, "cgpt-conv-101")
        self.assertEqual(d_user.content_delta, "")

        # Assistant thoughts message
        d_t1 = parser.feed(json.dumps({
            "v": {
                "message": {
                    "author": {"role": "assistant"},
                    "content": {"content_type": "thoughts", "thoughts": [{"summary": "Plan", "content": "Thinking... "}]},
                    "metadata": {"model_slug": "o3"},
                }
            }
        }))
        self.assertEqual(d_t1.thinking_delta, "Thinking... ")
        self.assertEqual(parser.model, "o3")

        # Assistant visible answer message + delta appends + shorthand carry-forward
        d_a0 = parser.feed(json.dumps({
            "v": {
                "message": {
                    "author": {"role": "assistant"},
                    "recipient": "all",
                    "content": {"content_type": "text", "parts": [""]},
                    "metadata": {"model_slug": "gpt-5"},
                }
            }
        }))
        self.assertEqual(d_a0.content_delta, "")
        self.assertEqual(parser.model, "gpt-5")

        d_a1 = parser.feed(json.dumps({"p": "/message/content/parts/0", "o": "append", "v": "Hello "}))
        self.assertEqual(d_a1.content_delta, "Hello ")

        d_a2 = parser.feed(json.dumps({"v": "from ChatGPT!"}))
        self.assertEqual(d_a2.content_delta, "from ChatGPT!")

        d_end = parser.feed(json.dumps({
            "o": "patch",
            "v": [{"p": "/message/status", "o": "replace", "v": "finished_successfully"}],
        }))
        self.assertTrue(d_end.done)
        self.assertEqual(parser.accumulated_thinking, "Thinking... ")
        self.assertEqual(parser.accumulated_content, "Hello from ChatGPT!")

    def test_classic_snapshot_stream_computes_incremental_deltas(self):
        parser = ChatGPTSSEParser()
        d1 = parser.feed(json.dumps({
            "conversation_id": "cgpt-classic-1",
            "message": {
                "author": {"role": "assistant"},
                "content": {"content_type": "text", "parts": ["Hel"]},
                "status": "in_progress",
                "metadata": {"model_slug": "gpt-4o"},
            },
        }))
        self.assertEqual(d1.content_delta, "Hel")
        self.assertFalse(d1.done)

        d2 = parser.feed(json.dumps({
            "conversation_id": "cgpt-classic-1",
            "message": {
                "author": {"role": "assistant"},
                "content": {"content_type": "text", "parts": ["Hello world"]},
                "status": "finished_successfully",
            },
        }))
        self.assertEqual(d2.content_delta, "lo world")
        self.assertTrue(d2.done)
        self.assertEqual(parser.accumulated_content, "Hello world")


MOCK_CHATGPT_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Mock ChatGPT</title></head>
<body>
  <div id="cgpt-turns"></div>
  <form id="cgpt-composer">
    <input id="img-only-upload" type="file" accept="image/*" style="display:none" />
    <input id="doc-upload" type="file" multiple style="display:none" />
    <div id="cgpt-attached"></div>
    <div id="prompt-textarea" contenteditable="true" class="ProseMirror"></div>
    <button id="composer-submit-button" data-testid="send-button" type="button" aria-label="Send prompt">Send</button>
  </form>
  <script>
    let attachedFiles = [];
    document.getElementById('doc-upload').addEventListener('change', async (e) => {
      attachedFiles = [];
      for (const f of e.target.files) {
        const text = await f.text();
        attachedFiles.push({ name: f.name, size: text.length });
      }
      document.getElementById('cgpt-attached').textContent = attachedFiles.map(f => f.name).join(', ');
    });

    document.querySelector('[data-testid="send-button"]').addEventListener('click', async () => {
      const box = document.getElementById('prompt-textarea');
      const prompt = (box.innerText || box.textContent || '').trim();
      box.innerText = '';

      if (prompt.includes('CGPT_DOM_MODE')) {
        const art = document.createElement('article');
        art.innerHTML =
          '<div data-message-author-role="assistant" data-message-id="cgpt-msg-1">' +
          '<div class="markdown prose"><h3>ChatGPT DOM</h3><p>Fallback worked cleanly!</p></div></div>' +
          '<button data-testid="copy-turn-action-button" aria-label="Copy">Copy</button>';
        document.getElementById('cgpt-turns').appendChild(art);
        return;
      }

      if (!window.location.pathname.includes('/c/')) {
        history.pushState({}, '', '/c/cgpt-session-555');
      }

      const resp = await fetch('/backend-api/f/conversation', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, files: attachedFiles })
      });

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      const art = document.createElement('article');
      const md = document.createElement('div');
      md.setAttribute('data-message-author-role', 'assistant');
      md.setAttribute('data-message-id', 'cgpt-sse-1');
      art.appendChild(md);
      document.getElementById('cgpt-turns').appendChild(art);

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


class _MockChatGPTHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        body = MOCK_CHATGPT_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.startswith("/backend-api/f/conversation"):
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

            frames = [
                {"v": {"conversation_id": "cgpt-session-555", "message": {"author": {"role": "user"}, "content": {"content_type": "text", "parts": [prompt]}}}},
                {"v": {"message": {"author": {"role": "assistant"}, "content": {"content_type": "thoughts", "thoughts": [{"content": "Reasoning step."}]}, "metadata": {"model_slug": "gpt-5"}}}},
                {"v": {"message": {"author": {"role": "assistant"}, "recipient": "all", "content": {"content_type": "text", "parts": [""]}, "metadata": {"model_slug": "gpt-5"}}}},
                {"p": "/message/content/parts/0", "o": "append", "v": "GPT: "},
                {"v": f"{prompt}{file_note}"},
                {"o": "patch", "v": [{"p": "/message/status", "o": "replace", "v": "finished_successfully"}]},
            ]
            for frame in frames:
                self.wfile.write(f"event: delta\ndata: {json.dumps(frame)}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.04)

            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        self.send_response(404)
        self.end_headers()


class ChatGPTBrowserE2ETests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockChatGPTHandler)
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

    def test_chatgpt_headless_browser_streaming_attachment_and_dom_fallback(self):
        profile_path = str(Path(self.tmpdir.name) / "chatgpt_profile_e2e")
        mgr = ProviderManager.get_instance()
        provider = ChatGPTBrowserProvider(
            base_url=self.base_url,
            profile_dir=profile_path,
        )
        mgr.set_provider_instance("chatgpt", provider)

        client = APIClient()
        try:
            r_pre = client.get("/browser/status/?provider=chatgpt")
            self.assertEqual(r_pre.status_code, 200)
            self.assertIn("chatgpt", r_pre.json()["supported_providers"])
            self.assertIn("qwen", r_pre.json()["supported_providers"])
            self.assertIn("deepseek", r_pre.json()["supported_providers"])
            self.assertFalse(r_pre.json()["running"])

            r_start = client.post("/browser/start/", {"provider": "chatgpt", "headless": True}, format="json")
            self.assertEqual(r_start.status_code, 200, r_start.content)
            self.assertTrue(r_start.json()["running"])
            self.assertTrue(r_start.json()["logged_in"])

            r_stream = client.post(
                "/browser/send/",
                {
                    "provider": "chatgpt",
                    "message": "Hello ChatGPT",
                    "stream": True,
                    "attachments": [
                        {
                            "filename": "system_prompt.md",
                            "content": "# ChatGPT System Prompt",
                            "mime_type": "text/markdown",
                        }
                    ],
                },
                format="json",
            )
            self.assertEqual(r_stream.status_code, 200)
            raw_stream = b"".join(r_stream.streaming_content).decode("utf-8")
            events = []
            for block in raw_stream.strip().split("\n\n"):
                for line in block.splitlines():
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))

            thinking = "".join(e["delta"] for e in events if e["chunk_type"] == "thinking")
            content = "".join(e["delta"] for e in events if e["chunk_type"] == "content")
            done_events = [e for e in events if e["chunk_type"] == "done"]

            self.assertEqual(thinking, "Reasoning step.")
            self.assertEqual(content, "GPT: Hello ChatGPT [attached:system_prompt.md]")
            self.assertEqual(len(done_events), 1)
            self.assertEqual(done_events[0]["session_id"], "cgpt-session-555")
            self.assertEqual(done_events[0]["model"], "gpt-5")

            # DOM fallback check
            r_dom = client.post(
                "/browser/send/",
                {"provider": "chatgpt", "message": "CGPT_DOM_MODE test", "stream": False},
                format="json",
            )
            self.assertEqual(r_dom.status_code, 200, r_dom.content)
            dom_data = r_dom.json()
            self.assertTrue(dom_data["success"])
            self.assertEqual(dom_data["source"], "dom-fallback")
            self.assertIn("### ChatGPT DOM", dom_data["message"])
            self.assertIn("Fallback worked cleanly!", dom_data["message"])

            r_stop = client.post("/browser/stop/", {"provider": "chatgpt"}, format="json")
            self.assertEqual(r_stop.status_code, 200)
            self.assertFalse(r_stop.json()["running"])
        finally:
            mgr.stop(provider="chatgpt")


class ZaiSSEParserTests(SimpleTestCase):
    def test_zai_native_envelope_phases_and_done(self):
        parser = ZaiSSEParser()

        d1 = parser.feed(json.dumps({
            "type": "chat:completion",
            "data": {
                "chat_id": "zai-chat-101",
                "model": "glm-5",
                "phase": "thinking",
                "delta_content": "First step. ",
            },
        }))
        self.assertEqual(d1.thinking_delta, "First step. ")
        self.assertEqual(d1.content_delta, "")
        self.assertEqual(d1.session_id, "zai-chat-101")
        self.assertEqual(d1.model, "glm-5")
        self.assertFalse(d1.done)

        d2 = parser.feed(json.dumps({
            "type": "chat:completion",
            "data": {
                "phase": "thinking",
                "delta_content": "Second step.",
            },
        }))
        self.assertEqual(d2.thinking_delta, "Second step.")

        d3 = parser.feed(json.dumps({
            "type": "chat:completion",
            "data": {
                "phase": "answer",
                "delta_content": "Hello ",
            },
        }))
        self.assertEqual(d3.content_delta, "Hello ")

        d4 = parser.feed(json.dumps({
            "type": "chat:completion",
            "data": {
                "phase": "answer",
                "delta_content": "from Z.ai!",
            },
        }))
        self.assertEqual(d4.content_delta, "from Z.ai!")

        d5 = parser.feed(json.dumps({
            "type": "chat:completion",
            "data": {"phase": "done"},
        }))
        self.assertTrue(d5.done)
        self.assertEqual(parser.accumulated_thinking, "First step. Second step.")
        self.assertEqual(parser.accumulated_content, "Hello from Z.ai!")

    def test_zai_edit_content_and_details_reasoning(self):
        parser = ZaiSSEParser()

        d1 = parser.feed(json.dumps({
            "type": "chat:completion",
            "data": {
                "phase": "answer",
                "delta_content": "Final ",
            },
        }))
        self.assertEqual(d1.content_delta, "Final ")

        d2 = parser.feed(json.dumps({
            "type": "chat:completion",
            "data": {
                "phase": "answer",
                "edit_index": 6,
                "edit_content": "Answer",
            },
        }))
        self.assertEqual(d2.content_delta, "Answer")
        self.assertEqual(parser.accumulated_content, "Final Answer")

        parser2 = ZaiSSEParser()
        d3 = parser2.feed(json.dumps({
            "type": "chat:completion",
            "data": {
                "phase": "answer",
                "edit_content": '<details type="reasoning"><summary>Thought</summary>Deep reasoning</details>\n\nClean reply',
            },
        }))
        self.assertEqual(d3.thinking_delta, "Deep reasoning")
        self.assertEqual(d3.content_delta, "Clean reply")

    def test_zai_openai_compatible_and_split_think_tags(self):
        parser = ZaiSSEParser()

        d1 = parser.feed(json.dumps({
            "model": "glm-4.7",
            "choices": [{"delta": {"reasoning_content": "Plan A. "}}],
        }))
        self.assertEqual(d1.thinking_delta, "Plan A. ")

        d2 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "Hi <thi"}}],
        }))
        d3 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "nk>inner</thi"}}],
        }))
        d4 = parser.feed(json.dumps({
            "choices": [{"delta": {"content": "nk> there"}, "finish_reason": "stop"}],
        }))
        self.assertEqual(d2.content_delta, "Hi ")
        self.assertEqual(d3.thinking_delta, "inner")
        self.assertEqual(d4.content_delta, " there")
        self.assertTrue(d4.done)
        self.assertEqual(parser.accumulated_thinking, "Plan A. inner")
        self.assertEqual(parser.accumulated_content, "Hi  there")

    def test_zai_registered_in_provider_manager(self):
        self.assertIn("zai", ProviderManager.list_supported_providers())
        provider = ZaiBrowserProvider()
        self.assertEqual(provider.provider_name, "zai")
        self.assertEqual(provider._extract_session_id_from_url("https://chat.z.ai/c/abc-123_xyz"), "abc-123_xyz")
        self.assertEqual(provider.profile_dir.name, "zai_profile")

import sys
from pathlib import Path
from django.core.management.base import BaseCommand

from providers_module.base import Attachment
from providers_module.manager import ProviderManager


class Command(BaseCommand):
    help = (
        "Interactive CLI to launch, authenticate, and test the Circle Harness "
        "Playwright browser engine (visible or headless) with live token streaming."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--provider",
            default="deepseek",
            help="Provider name (default: deepseek)",
        )
        parser.add_argument(
            "--headless",
            action="store_true",
            help="Launch browser in headless mode (requires prior login in persistent profile)",
        )
        parser.add_argument(
            "--message",
            default="",
            help="Optional single prompt to send non-interactively and exit",
        )
        parser.add_argument(
            "--attach",
            default="",
            help="Optional path to a local file to attach with --message",
        )
        parser.add_argument(
            "--new-chat",
            action="store_true",
            help="Start a new chat before sending --message",
        )
        parser.add_argument(
            "--debug-sse",
            action="store_true",
            help="Print raw intercepted SSE events to stdout for diagnostics",
        )

    def handle(self, *args, **options):
        try:
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.kernel32.SetConsoleOutputCP(65001)
                ctypes.windll.kernel32.SetConsoleCP(65001)
            if sys.stdout and hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

        provider = options["provider"]
        headless = options["headless"]
        single_msg = options["message"].strip()
        attach_path = options["attach"].strip()
        new_chat = options["new_chat"]
        debug_sse = options["debug_sse"]

        mgr = ProviderManager.get_instance()
        if debug_sse:
            p_inst = mgr.get_provider(provider)
            if hasattr(p_inst, "debug_sse"):
                p_inst.debug_sse = True

        self.stdout.write(
            self.style.NOTICE(
                f"Launching '{provider}' browser engine (headless={headless})..."
            )
        )
        status = mgr.start(provider=provider, headless=headless)
        self.stdout.write(
            self.style.SUCCESS(
                f"Browser running | channel={status.browser_channel} | profile={status.profile_dir}"
            )
        )
        self.stdout.write(f"URL: {status.current_url} | logged_in={status.logged_in}")

        if not status.logged_in:
            if headless:
                self.stderr.write(
                    self.style.ERROR(
                        "Not logged in! Run once WITHOUT --headless so you can log in and persist cookies:\n"
                        "  python manage.py test_browser"
                    )
                )
                mgr.stop(provider=provider)
                return

            self.stdout.write(
                self.style.WARNING(
                    "\nPlease log in to DeepSeek in the opened browser window, then press ENTER here..."
                )
            )
            input()
            status = mgr.get_status(provider=provider, check_auth=True)
            if not status.logged_in:
                self.stderr.write(
                    self.style.ERROR("Still not detected as logged in. Check the browser window and try again.")
                )
                mgr.stop(provider=provider)
                return
            self.stdout.write(self.style.SUCCESS("Login detected and saved to persistent profile!"))

        attachments = []
        if attach_path:
            p = Path(attach_path)
            if not p.exists():
                self.stderr.write(self.style.ERROR(f"Attachment file not found: {p}"))
                mgr.stop(provider=provider)
                return
            attachments.append(
                Attachment(filename=p.name, content=p.read_text(encoding="utf-8"))
            )

        try:
            if single_msg:
                self._stream_prompt(
                    mgr,
                    provider=provider,
                    prompt=single_msg,
                    new_chat=new_chat,
                    attachments=attachments or None,
                )
                return

            self.stdout.write(
                "\nInteractive mode ready. Commands: /new (new chat), /headless, /visible, /status, /quit\n"
            )
            while True:
                try:
                    prompt = input("\nYou> ").strip()
                except (EOFError, KeyboardInterrupt):
                    break

                if not prompt:
                    continue
                if prompt in ("/quit", "/exit"):
                    break
                if prompt == "/new":
                    res = mgr.open_new_chat(provider=provider)
                    self.stdout.write(self.style.SUCCESS(f"Opened new chat: {res['url']}"))
                    continue
                if prompt == "/status":
                    st = mgr.get_status(provider=provider)
                    self.stdout.write(str(st.to_dict()))
                    continue
                if prompt == "/headless":
                    st = mgr.start(provider=provider, headless=True)
                    self.stdout.write(self.style.SUCCESS(f"Switched to headless={st.headless} | logged_in={st.logged_in}"))
                    continue
                if prompt == "/visible":
                    st = mgr.start(provider=provider, headless=False)
                    self.stdout.write(self.style.SUCCESS(f"Switched to headless={st.headless} | logged_in={st.logged_in}"))
                    continue

                self._stream_prompt(mgr, provider=provider, prompt=prompt)
        finally:
            self.stdout.write("\nClosing browser and persisting session...")
            mgr.stop(provider=provider)

    def _stream_prompt(self, mgr: ProviderManager, *, provider: str, prompt: str, new_chat: bool = False, attachments=None):
        in_thinking = False
        in_content = False

        for chunk in mgr.stream_message(
            prompt,
            provider=provider,
            new_chat=new_chat,
            attachments=attachments,
        ):
            if chunk.chunk_type == "status":
                self.stdout.write(self.style.NOTICE(f"[{chunk.delta}]"))
            elif chunk.chunk_type == "thinking":
                if not in_thinking:
                    in_thinking = True
                    self.stdout.write("\n--- Thinking ---\n", ending="")
                self.stdout.write(chunk.delta, ending="")
                self.stdout.flush()
            elif chunk.chunk_type == "content":
                if not in_content:
                    in_content = True
                    self.stdout.write("\n--- Assistant ---\n", ending="")
                self.stdout.write(chunk.delta, ending="")
                self.stdout.flush()
            elif chunk.chunk_type == "done":
                self.stdout.write(
                    f"\n\n[Done | session_id={chunk.session_id} | source={chunk.metadata.get('source')}]"
                )
            elif chunk.chunk_type == "error":
                self.stderr.write(self.style.ERROR(f"\n[Error] {chunk.delta}"))

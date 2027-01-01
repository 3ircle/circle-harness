"""
Standalone entrypoint for the packaged Circle Harness Django backend.
Runs pending SQLite migrations automatically and serves the threaded HTTP server.
"""

import os
import sys
from pathlib import Path


def main() -> None:
    if getattr(sys, "frozen", False):
        bundle_dir = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        if str(bundle_dir) not in sys.path:
            sys.path.insert(0, str(bundle_dir))
    else:
        backend_dir = Path(__file__).resolve().parent
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")

    import django
    from django.core.management import call_command

    django.setup()

    # Ensure dynamic Django/DRF modules are bundled by PyInstaller
    import core.middleware  # noqa: F401
    import core.urls  # noqa: F401
    import core.wsgi  # noqa: F401
    import chat_module.urls  # noqa: F401
    import chat_module.views  # noqa: F401
    import providers_module.chatgpt_browser  # noqa: F401
    import providers_module.chatgpt_sse_parser  # noqa: F401
    import providers_module.qwen_browser  # noqa: F401
    import providers_module.qwen_sse_parser  # noqa: F401
    import providers_module.zai_browser  # noqa: F401
    import providers_module.zai_sse_parser  # noqa: F401
    import providers_module.urls  # noqa: F401
    import providers_module.views  # noqa: F401
    import tools_module.builtin  # noqa: F401
    import utils_module.views  # noqa: F401

    # Ensure SQLite schema is initialized in CIRCLE_DATA_DIR
    call_command("migrate", interactive=False, verbosity=0)

    host = os.environ.get("CIRCLE_BACKEND_HOST", "127.0.0.1")
    port = os.environ.get("CIRCLE_BACKEND_PORT", "8000")
    call_command(
        "runserver",
        f"{host}:{port}",
        use_reloader=False,
        use_threading=True,
        verbosity=1,
    )


if __name__ == "__main__":
    main()

# Circle Harness

A local coding agent cockpit combining a Django tool-execution backend, a Playwright-powered DeepSeek web bridge, isolated Git Worktree workspaces, and an Electron + React desktop interface.

## Architecture

- **`backend/`** — Django + DRF server providing:
  - **`chat_module/`** — Session persistence, autonomous multi-step agent loop (SSE streaming), approval flow, and workspace diff endpoints.
  - **`providers_module/`** — Persistent-profile Playwright browser bridge for DeepSeek Web with real-time SSE interception and human-in-the-loop captcha/login recovery.
  - **`tools_module/`** — Sandboxed workspace tools (`read_file`, `write_file`, `edit_file`, `list_dir`, `glob_files`, `grep_search`, `bash`), permission modes (`manual`, `accept_edits`, `plan`, `bypass_permissions`), and unified diff generation.
  - **`utils_module/`** — Git Worktree lifecycle management (create, status, diff, squash/ff/merge, discard) and system prompt generation.
- **`desktop/`** — Electron + React + TypeScript + Tailwind CSS desktop client with project grouping, tool activity cards, approval banners, live diff drawer, and Git Worktree management modal.

## Quick Start

### 1. Backend Setup

```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
python manage.py migrate
```

### 2. Desktop App Setup

```bash
cd desktop
npm install
npm run build:ui
```

### 3. Run

On Windows, run `start-circle.bat` from the repository root, or start manually:

```bash
# Terminal 1: Backend
cd backend
python manage.py runserver 127.0.0.1:8000 --noreload

# Terminal 2: Desktop UI (Electron)
cd desktop
npm run start
```

For hot-reload development:

```bash
cd desktop
npm run dev
```

## Windows Releases (CI/CD)

Every push to `main` automatically runs backend tests, bundles the standalone Django backend and Electron app into `Circle-<version>-Portable.exe` and `Circle-Setup-<version>.exe`, and publishes them to **GitHub Releases** via `.github/workflows/release-windows.yml`.

## Running Tests

```bash
cd backend
python manage.py test
```

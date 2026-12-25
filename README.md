# UNO — Personal Software AI Agent Ecosystem

**Uno** is your local, single-user **agentic harness and AI companion** — built to monitor jobs, spin up right-sized sub-agents, enforce hard guardrails, remember tasks session-by-session with compact summaries, and work across your **laptop (voice-first + auto-hiding top-right hanging mascot)** and **mobile phone (installable PWA)**.

> **Minimal setup:** Runs on **Python 3.12 stdlib** (`sqlite3` + FTS5, `asyncio`, HTTP+SSE, `tkinter`). Only **2 optional packages** are needed for system-wide background voice outside the browser (`SpeechRecognition` + `pyaudio`).

## Quick Start (After Cloning)
```powershell
git clone https://github.com/YPS7/UNO.git
cd UNO

# 1. Create your local secret config (NEVER committed!)
Copy-Item .env.example backend\.env
# Edit backend\.env and add your LLM_PROVIDER + LLM_API_KEY (e.g. openrouter / openrouter/free)

# 2. (Optional) Enable system-wide background voice wake ("Uno lets work")
pip install SpeechRecognition pyaudio

# 3. Install Desktop & optional Startup shortcut (Windows)
# Double-click: installers\windows\install_uno.bat
```

## Run Manually (3 Terminals)
```powershell
# 1. Backend server (open http://127.0.0.1:8787 only when you want the UI)
cd backend; python -m app.server

# 2. Auto-hiding hanging top-right widget (0 pixels until woken!)
python desktop\uno_widget.py

# 3. System-wide background voice listener (works with UI completely closed)
python desktop\uno_voice.py
```

## Voice Commands
- **`"Uno lets work"`** → wakes Uno, asks what to monitor, drops down the hanging widget
- **`"Uno go to sleep"`** → sleeps & hides the widget (also auto-sleeps after **3 minutes** of silence!)

## Offline Evals (0 API Tokens)
```powershell
python -m unittest discover -s tests -v
```

## Phone Install & Connectors
- **Android PWA:** [`installers/android/README.md`](installers/android/README.md)
- **iOS PWA + Siri Shortcut:** [`installers/ios/README.md`](installers/ios/README.md)
- **GitHub / Gmail / Calendar:** [`docs/MEMORY_AND_INTEGRATIONS.md`](docs/MEMORY_AND_INTEGRATIONS.md)

## Docs
- [`docs/PRD.md`](docs/PRD.md) · [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/MAIN_AGENT_SPEC.md`](docs/MAIN_AGENT_SPEC.md) · [`docs/GUARDRAILS.md`](docs/GUARDRAILS.md) · [`docs/EVALS.md`](docs/EVALS.md) · [`docs/MVP_DEV_PLAN.md`](docs/MVP_DEV_PLAN.md)

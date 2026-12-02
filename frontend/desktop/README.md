# Windows desktop foundation

This Electron foundation reuses the existing React production build and starts one FastAPI child process owned by the desktop app. Both listeners bind only to 127.0.0.1. The API token is generated per launch, passed only through the child process environment, returned to the trusted renderer through one validated preload call, and never persisted or logged.

The renderer uses context isolation, Chromium sandboxing, and no Node integration. The local HTTP host serves only dist/, rejects cross-origin API access, and proxies authenticated API requests to the loopback backend. Navigation, popups, and permission requests are denied.

For now this is a development shell that depends on the existing AI-Agent checkout and its .venv. It does not package Python, Ollama, user data, or a Windows installer. The browser website and its existing start/connect scripts remain available.

Ollama lifecycle: the desktop app reuses a healthy local service. If unavailable, it starts the existing Windows Ollama installation only when port 11434 is free, binds it to 127.0.0.1, and stops only the child process it started. It does not download Ollama or terminate an unrelated process. The desktop backend receives explicit loopback API URLs; the normal browser configuration remains unchanged.

Native controls: the app menu provides Show, Hide to Tray, Reload, About and explicit Quit actions with keyboard shortcuts. Closing the window hides it to the tray; selecting Quit stops only app-owned services. The tray menu reopens the window or quits. A privacy-neutral ready notification is shown after startup, when Windows reports notifications as supported; clicking it restores the app.

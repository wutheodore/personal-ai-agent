# Personal AI Agent

A local AI workspace with a Python/FastAPI backend, a React + TypeScript frontend, and an Electron desktop entry point. The backend is configured to use a local Ollama model.

## Version status

- V0.25 was reported finalized after the owner confirmed all 30 Phase 7D.6F checks passed.
- The frontend package currently identifies itself as `0.26.0-dev.0`.
- Electron desktop source is present. A released V0.26 desktop build or Windows installer has not been verified.

## Requirements

- Windows 10/11
- Python 3.12
- Node.js and npm compatible with the versions declared in `frontend/package-lock.json`
- Ollama with the configured `qwen3:1.7b` model for local inference

## Setup

1. Create and install the Python environment from the repository root:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Start the authenticated local API from PowerShell:

   ```powershell
   .\start_api_local.ps1
   ```

   This script generates an API token locally and stores it using Windows DPAPI under the current user's local application data. Do not copy that token file into the repository.

3. In another PowerShell window, start the web frontend:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

4. Start Ollama and make the configured model available before using local inference.

The API launcher expects the project virtual environment above. The frontend's development server and API configuration are intended for local use.

## Desktop source

The Electron entry point and desktop integration files are under `frontend/desktop/`. The package manifest provides a `desktop` script that builds the frontend and launches Electron for development. Packaging and installer creation are not documented as a completed release step.

## Tests and checks

Python test files are in the repository root and `tests/`. Frontend tests are alongside the desktop and source files. Automated tests and builds were not run as part of preparing this GitHub upload.

## Local-only content

The root `.gitignore` excludes virtual environments, Node dependencies, databases and runtime history, backups, local workspaces, knowledge-base documents, secrets, models, archives, and build or installer outputs. These remain on the computer and are not part of this repository.

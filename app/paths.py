"""Shared runtime paths for source and installed builds."""
import os
from pathlib import Path


_DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_CONFIGURED_PROJECT_ROOT = os.environ.get("AGENT_PROJECT_ROOT")
PROJECT_ROOT = Path(_CONFIGURED_PROJECT_ROOT).resolve() if _CONFIGURED_PROJECT_ROOT else _DEFAULT_PROJECT_ROOT

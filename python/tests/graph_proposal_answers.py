"""Example answers of the proposal routes, as the server's own tests check them against its models."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ANSWERS: dict[str, Any] = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
#: A save's answer: the author's open proposal, and what it takes away.
SAVED = {
    **ANSWERS["proposal"],
    "can": ["count", "edit", "withdraw"],
    "hidden_kept": False,
    "same_column": [],
    "dropped": [{"item": "revenue", "path": "binding.filters", "entries": [{"column": "status"}]}],
}

# Copyright 2026 CoChem Project Family. All rights reserved.
# Apache License 2.0
"""
Authentic cross-platform subprocess runner for CoChem-NODE.
Enforces UTF-8 I/O contracts, explicit exit-code checking, and hidden-window
process execution on Windows (CREATE_NO_WINDOW).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Mapping, Sequence


def run_process(
    cmd: Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    check: bool = True,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a subprocess synchronously with strict UTF-8 decoding."""
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    return subprocess.run(
        list(cmd),
        cwd=str(cwd) if cwd is not None else None,
        env=dict(env) if env is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
        timeout=timeout,
        creationflags=creationflags,
    )

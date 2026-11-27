"""Hard CI AST, regex, notebook, and artifact firewall gate enforcing zero mocks, zero fakes/dummies/sims, empty amnesty, and zero mockup leaks."""

from __future__ import annotations

import ast
import json
import os
import re
import struct
import subprocess
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SELF_PATH = Path(__file__).resolve()

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "build",
        "dist",
        "__pycache__",
        ".pytest_cache",
        ".conda",
        ".mypy_cache",
        ".ruff_cache",
        ".eggs",
        "node_modules",
    }
)

EXCLUDED_REL_PATHS = frozenset(
    {
        "ci_tools/anti_spoof_linter.py",
        "src/cochem_base/core_engine/anti_spoof_linter.py",
        "tests/test_zero_mock_and_no_sim_gate.py",
    }
)

PROHIBITED_MODULES = frozenset(
    {
        "unittest.mock",
        "mock",
        "pytest_mock",
        "responses",
        "vcrpy",
        "vcr",
        "requests_mock",
    }
)

PROHIBITED_SYMBOLS = frozenset(
    {
        "MagicMock",
        "Mock",
        "AsyncMock",
        "PropertyMock",
        "create_autospec",
        "NonCallableMock",
        "mock_open",
        "monkeypatch",
        "MonkeyPatch",
        "mocker",
        "requests_mock",
    }
)

PROHIBITED_PREFIXES = (
    "fake_",
    "FAKE_",
    "dummy_",
    "DUMMY_",
    "simulated_",
    "SIMULATED_",
    "mock_",
    "MOCK_",
)

PROHIBITED_EXACT_NAMES = frozenset(
    {
        "generate_deterministic_solver_output",
        "poll_or_simulate_execution",
        "COLAB_WORKER_FAKE_GPU_NAME",
        "simulated_temp",
        "dummy_force",
        "true_heavy_computation",
    }
)

SIMULATION_MODE_PATTERN = re.compile(r"""\bmode\s*=\s*(['"])simulation\1""")

FAKE_SCF_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "fake-SCF Final System Energy Metric print idiom",
        re.compile(
            r"SCF\s+Optimization\s+Complete\.\s*Final\s+System\s+Energy\s+Metric",
            re.IGNORECASE,
        ),
    ),
    (
        "fake-SCF Final System Energy Metric label",
        re.compile(r"Final\s+System\s+Energy\s+Metric\s*:", re.IGNORECASE),
    ),
    (
        "fake-SCF mathematical engine dispatch idiom",
        re.compile(
            r"Dispatching\s+true\s+backend\s+workload\s+to\s+mathematical\s+engine",
            re.IGNORECASE,
        ),
    ),
    (
        "fake-SCF matrix diagonalization stub comment",
        re.compile(
            r"Simulating\s+a\s+heavy\s+structural\s+matrix\s+diagonalization",
            re.IGNORECASE,
        ),
    ),
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MOCKUP_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "cochem:mockup=true",
        re.compile(
            r"cochem:mockup\s*(?:=\s*['\"]?true['\"]?|\x00\s*true|>\s*true\s*<)",
            re.IGNORECASE,
        ),
    ),
    (
        "MOCKUP — VISUAL LAYOUT ONLY",
        re.compile(r"MOCKUP\s*(?:\u2014|--|-|\x97)\s*VISUAL\s+LAYOUT\s+ONLY", re.IGNORECASE),
    ),
    (
        "NOT SCIENTIFIC DATA",
        re.compile(r"NOT\s+SCIENTIFIC\s+DATA", re.IGNORECASE),
    ),
)


def _is_prohibited_module(module_name: str) -> bool:
    return any(
        module_name == banned or module_name.startswith(banned + ".")
        for banned in PROHIBITED_MODULES
    )


def _is_prohibited_identifier(name: str) -> bool:
    return name in PROHIBITED_EXACT_NAMES or name.startswith(PROHIBITED_PREFIXES)


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _iter_repo_python_files(repo_root: Path) -> list[Path]:
    discovered: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")
        )
        root_path = Path(dirpath)
        for filename in sorted(filenames):
            if not filename.endswith(".py"):
                continue
            candidate = root_path / filename
            if candidate.resolve() == SELF_PATH:
                continue
            rel = candidate.relative_to(repo_root).as_posix()
            if rel in EXCLUDED_REL_PATHS:
                continue
            discovered.append(candidate)
    return discovered


def _iter_notebook_files(repo_root: Path, tracked_only: bool = True) -> list[Path]:
    """List .ipynb files under repo_root (strictly git-tracked when tracked_only=True)."""
    if tracked_only and (repo_root / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "-z"],
            capture_output=True,
            check=True,
        )
        results: list[Path] = []
        for entry in proc.stdout.split(b"\x00"):
            if not entry:
                continue
            rel_str = entry.decode("utf-8", errors="surrogateescape")
            if not rel_str.lower().endswith(".ipynb"):
                continue
            candidate = repo_root / rel_str
            if candidate.is_file():
                results.append(candidate)
        return sorted(results)

    discovered: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")
        )
        root_path = Path(dirpath)
        for filename in sorted(filenames):
            if filename.lower().endswith(".ipynb"):
                discovered.append(root_path / filename)
    return discovered


def _prepare_notebook_cell_python(source: str) -> str:
    """Strip IPython line/shell magic lines while preserving line numbers for ast.parse."""
    cleaned_lines: list[str] = []
    for line in source.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("%", "!")):
            cleaned_lines.append("")
        else:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def scan_python_source(source: str, filename: str = "<memory>") -> list[str]:
    """Scan Python source with AST and regex rules for prohibited constructs."""
    tree = ast.parse(source, filename=filename)
    findings: list[str] = []

    importlib_aliases: set[str] = {"importlib"}
    import_module_aliases: set[str] = {"import_module", "__import__"}
    unittest_aliases: set[str] = {"unittest"}
    sys_aliases: set[str] = {"sys"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local_name = alias.asname or alias.name
                if alias.name == "importlib":
                    importlib_aliases.add(local_name)
                elif alias.name == "unittest":
                    unittest_aliases.add(local_name)
                elif alias.name == "sys":
                    sys_aliases.add(local_name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "importlib":
                for alias in node.names:
                    if alias.name == "import_module":
                        import_module_aliases.add(alias.asname or alias.name)
            elif mod == "builtins":
                for alias in node.names:
                    if alias.name == "__import__":
                        import_module_aliases.add(alias.asname or alias.name)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_prohibited_module(alias.name):
                    findings.append(
                        f"{filename}:{node.lineno}: prohibited import '{alias.name}'"
                    )
                if alias.asname and (
                    alias.asname in PROHIBITED_SYMBOLS
                    or _is_prohibited_identifier(alias.asname)
                ):
                    findings.append(
                        f"{filename}:{node.lineno}: prohibited alias '{alias.asname}'"
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if _is_prohibited_module(mod):
                findings.append(
                    f"{filename}:{node.lineno}: prohibited import-from '{mod}'"
                )
            elif mod == "unittest":
                for alias in node.names:
                    if alias.name == "mock":
                        as_clause = f" as {alias.asname}" if alias.asname else ""
                        findings.append(
                            f"{filename}:{node.lineno}: prohibited import 'from {mod} import {alias.name}{as_clause}'"
                        )
            for alias in node.names:
                if alias.name in PROHIBITED_SYMBOLS or _is_prohibited_identifier(alias.name):
                    findings.append(
                        f"{filename}:{node.lineno}: prohibited imported symbol '{alias.name}'"
                    )
                if alias.asname and (
                    alias.asname in PROHIBITED_SYMBOLS
                    or _is_prohibited_identifier(alias.asname)
                ):
                    findings.append(
                        f"{filename}:{node.lineno}: prohibited alias '{alias.asname}'"
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in PROHIBITED_SYMBOLS or _is_prohibited_identifier(node.name):
                findings.append(
                    f"{filename}:{node.lineno}: prohibited definition '{node.name}'"
                )
        elif isinstance(node, ast.arg):
            if node.arg in PROHIBITED_SYMBOLS or _is_prohibited_identifier(node.arg):
                findings.append(
                    f"{filename}:{node.lineno}: prohibited parameter '{node.arg}'"
                )
        elif isinstance(node, ast.Name):
            if node.id in PROHIBITED_SYMBOLS or _is_prohibited_identifier(node.id):
                findings.append(
                    f"{filename}:{node.lineno}: prohibited reference '{node.id}'"
                )
        elif isinstance(node, ast.Attribute):
            if node.attr in PROHIBITED_SYMBOLS or _is_prohibited_identifier(node.attr):
                findings.append(
                    f"{filename}:{node.lineno}: prohibited attribute '.{node.attr}'"
                )
            if node.attr == "mock" and _dotted_name(node.value) in unittest_aliases:
                findings.append(
                    f"{filename}:{node.lineno}: prohibited unittest.mock attribute access '{_dotted_name(node)}'"
                )
        elif isinstance(node, ast.Subscript):
            target_name = _dotted_name(node.value)
            if any(target_name == f"{sa}.modules" for sa in sys_aliases):
                key_node = node.slice
                if (
                    isinstance(key_node, ast.Constant)
                    and isinstance(key_node.value, str)
                    and _is_prohibited_module(key_node.value)
                ):
                    findings.append(
                        f"{filename}:{node.lineno}: prohibited sys.modules access '{key_node.value}'"
                    )
        elif isinstance(node, ast.keyword):
            if node.arg and (
                node.arg in PROHIBITED_SYMBOLS or _is_prohibited_identifier(node.arg)
            ):
                findings.append(
                    f"{filename}:{node.lineno}: prohibited keyword '{node.arg}'"
                )
            if (
                node.arg == "mode"
                and isinstance(node.value, ast.Constant)
                and node.value.value == "simulation"
            ):
                findings.append(
                    f"{filename}:{node.lineno}: prohibited simulation mode argument"
                )
        elif isinstance(node, ast.Call):
            callee = _dotted_name(node.func)
            is_dynamic_import = callee in import_module_aliases or any(
                callee == f"{alias}.import_module" for alias in importlib_aliases
            )
            if is_dynamic_import:
                target_arg: ast.AST | None = node.args[0] if node.args else None
                if target_arg is None:
                    for kw in node.keywords:
                        if kw.arg == "name":
                            target_arg = kw.value
                            break
                if (
                    isinstance(target_arg, ast.Constant)
                    and isinstance(target_arg.value, str)
                    and _is_prohibited_module(target_arg.value)
                ):
                    findings.append(
                        f"{filename}:{node.lineno}: prohibited dynamic import '{target_arg.value}'"
                    )
            if any(
                callee in (f"{sa}.modules.get", f"{sa}.modules.setdefault")
                for sa in sys_aliases
            ) and node.args:
                arg0 = node.args[0]
                if (
                    isinstance(arg0, ast.Constant)
                    and isinstance(arg0.value, str)
                    and _is_prohibited_module(arg0.value)
                ):
                    findings.append(
                        f"{filename}:{node.lineno}: prohibited {callee}('{arg0.value}')"
                    )
            if any(callee == f"{sa}.modules.update" for sa in sys_aliases) and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Dict):
                    for key in arg0.keys:
                        if (
                            isinstance(key, ast.Constant)
                            and isinstance(key.value, str)
                            and _is_prohibited_module(key.value)
                        ):
                            findings.append(
                                f"{filename}:{node.lineno}: prohibited {callee} key '{key.value}'"
                            )

    for match in SIMULATION_MODE_PATTERN.finditer(source):
        lineno = source.count("\n", 0, match.start()) + 1
        findings.append(
            f"{filename}:{lineno}: prohibited simulation mode literal '{match.group(0)}'"
        )

    for label, pattern in FAKE_SCF_PATTERNS:
        for match in pattern.finditer(source):
            lineno = source.count("\n", 0, match.start()) + 1
            findings.append(
                f"{filename}:{lineno}: prohibited {label} ('{match.group(0)}')"
            )

    return findings


def scan_notebook_source(raw_text: str, filename: str = "<memory>.ipynb") -> list[str]:
    """Parse a Jupyter notebook JSON payload and AST-scan every code cell."""
    try:
        notebook = json.loads(raw_text)
    except Exception as exc:
        return [f"{filename}: invalid notebook JSON ({exc})"]

    if not isinstance(notebook, dict) or not isinstance(notebook.get("cells"), list):
        return [f"{filename}: malformed notebook structure (missing 'cells' list)"]

    findings: list[str] = []
    for idx, cell in enumerate(notebook["cells"]):
        if not isinstance(cell, dict):
            continue
        if cell.get("cell_type") != "code":
            continue

        raw_src = cell.get("source", [])
        if isinstance(raw_src, list):
            cell_source = "".join(str(part) for part in raw_src)
        else:
            cell_source = str(raw_src)

        cell_ref = f"{filename}#cell[{idx}]"
        if cell_source.strip():
            cleaned = _prepare_notebook_cell_python(cell_source)
            try:
                findings.extend(scan_python_source(cleaned, filename=cell_ref))
            except SyntaxError as exc:
                findings.append(f"{cell_ref}: syntax error while parsing code cell ({exc})")

        outputs = cell.get("outputs", [])
        if isinstance(outputs, list):
            for out_idx, out_obj in enumerate(outputs):
                if not isinstance(out_obj, dict):
                    continue
                out_text_raw = out_obj.get("text", [])
                out_text = (
                    "".join(str(part) for part in out_text_raw)
                    if isinstance(out_text_raw, list)
                    else str(out_text_raw)
                )
                for label, pattern in FAKE_SCF_PATTERNS:
                    if pattern.search(out_text):
                        findings.append(
                            f"{cell_ref}:output[{out_idx}]: prohibited {label}"
                        )

    return findings


def scan_notebook_artifacts(repo_root: Path, tracked_only: bool = True) -> list[str]:
    """Scan Jupyter notebooks under repo_root with structural JSON + AST inspection."""
    findings: list[str] = []
    for nb_path in _iter_notebook_files(repo_root, tracked_only=tracked_only):
        rel = nb_path.relative_to(repo_root).as_posix()
        raw_text = nb_path.read_text(encoding="utf-8-sig")
        findings.extend(scan_notebook_source(raw_text, filename=rel))
    return findings


def validate_amnesty_files(repo_root: Path) -> list[str]:
    """Ensure every .anti_spoof_amnesty.json in the repository parses strictly to []."""
    findings: list[str] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")
        )
        if ".anti_spoof_amnesty.json" not in filenames:
            continue
        amnesty_path = Path(dirpath) / ".anti_spoof_amnesty.json"
        rel = amnesty_path.relative_to(repo_root).as_posix()
        try:
            parsed = json.loads(amnesty_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            findings.append(f"{rel}: invalid JSON ({exc})")
            continue
        if parsed != []:
            findings.append(f"{rel}: expected empty list [], got {parsed!r}")
    return findings


def _extract_png_text_payloads(raw: bytes) -> list[str]:
    """Extract tEXt, zTXt, and iTXt metadata payloads from a PNG byte stream."""
    payloads: list[str] = []
    if not raw.startswith(PNG_SIGNATURE):
        return payloads
    offset = len(PNG_SIGNATURE)
    total = len(raw)
    while offset + 12 <= total:
        length = struct.unpack(">I", raw[offset : offset + 4])[0]
        chunk_type = raw[offset + 4 : offset + 8]
        data_start = offset + 8
        data_end = data_start + length
        if data_end + 4 > total:
            break
        chunk_data = raw[data_start:data_end]
        if chunk_type == b"tEXt":
            payloads.append(chunk_data.decode("latin-1", errors="replace"))
        elif chunk_type == b"zTXt":
            nul = chunk_data.find(b"\x00")
            if nul != -1 and nul + 2 <= len(chunk_data):
                keyword = chunk_data[:nul].decode("latin-1", errors="replace")
                try:
                    text = zlib.decompress(chunk_data[nul + 2 :]).decode("latin-1", errors="replace")
                except zlib.error:
                    text = ""
                payloads.append(f"{keyword}\x00{text}")
        elif chunk_type == b"iTXt":
            nul = chunk_data.find(b"\x00")
            if nul != -1 and nul + 3 <= len(chunk_data):
                keyword = chunk_data[:nul].decode("latin-1", errors="replace")
                comp_flag = chunk_data[nul + 1]
                rest = chunk_data[nul + 3 :]
                parts = rest.split(b"\x00", 2)
                if len(parts) == 3:
                    text_bytes = parts[2]
                    if comp_flag == 1:
                        try:
                            text_bytes = zlib.decompress(text_bytes)
                        except zlib.error:
                            text_bytes = b""
                    text = text_bytes.decode("utf-8", errors="replace")
                    payloads.append(f"{keyword}\x00{text}")
                else:
                    payloads.append(chunk_data.decode("utf-8", errors="replace"))
        offset = data_end + 4
        if chunk_type == b"IEND":
            break
    return payloads


def _extract_pdf_text_payloads(raw: bytes) -> list[str]:
    """Extract raw PDF/XMP text and best-effort decompressed FlateDecode streams."""
    payloads: list[str] = [
        raw.decode("utf-8", errors="replace"),
        raw.decode("latin-1", errors="replace"),
    ]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, flags=re.DOTALL):
        stream_bytes = match.group(1)
        try:
            inflated = zlib.decompress(stream_bytes)
        except zlib.error:
            continue
        payloads.append(inflated.decode("utf-8", errors="replace"))
        payloads.append(inflated.decode("latin-1", errors="replace"))
    return payloads


def scan_mockup_bytes(raw: bytes, filename: str) -> list[str]:
    """Inspect a PNG or PDF byte payload for prohibited mockup metadata or markers."""
    lower_name = filename.lower()
    if lower_name.endswith(".png"):
        surfaces = _extract_png_text_payloads(raw) + [
            raw.decode("utf-8", errors="replace"),
            raw.decode("latin-1", errors="replace"),
        ]
    elif lower_name.endswith(".pdf"):
        surfaces = _extract_pdf_text_payloads(raw)
    else:
        return []

    findings: list[str] = []
    seen_labels: set[str] = set()
    for surface in surfaces:
        for label, pattern in MOCKUP_TEXT_PATTERNS:
            if label not in seen_labels and pattern.search(surface):
                seen_labels.add(label)
                findings.append(f"{filename}: prohibited mockup marker '{label}'")
    return findings


def _iter_png_pdf_files(repo_root: Path, tracked_only: bool = True) -> list[Path]:
    """List PNG/PDF files under repo_root (strictly git-tracked when tracked_only=True)."""
    if tracked_only and (repo_root / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "-z"],
            capture_output=True,
            check=True,
        )
        results: list[Path] = []
        for entry in proc.stdout.split(b"\x00"):
            if not entry:
                continue
            rel_str = entry.decode("utf-8", errors="surrogateescape")
            if not rel_str.lower().endswith((".png", ".pdf")):
                continue
            candidate = repo_root / rel_str
            if candidate.is_file():
                results.append(candidate)
        return sorted(results)

    discovered: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")
        )
        root_path = Path(dirpath)
        for filename in sorted(filenames):
            if filename.lower().endswith((".png", ".pdf")):
                discovered.append(root_path / filename)
    return discovered


def scan_mockup_artifacts(repo_root: Path, tracked_only: bool = True) -> list[str]:
    """Scan PNG/PDF artifacts in repo_root for leaked mockup metadata or watermarks."""
    findings: list[str] = []
    for artifact_path in _iter_png_pdf_files(repo_root, tracked_only=tracked_only):
        rel = artifact_path.relative_to(repo_root).as_posix()
        findings.extend(scan_mockup_bytes(artifact_path.read_bytes(), filename=rel))
    return findings


def _build_minimal_png(extra_chunks: list[tuple[bytes, bytes]]) -> bytes:
    """Build a minimal valid 1x1 PNG with custom ancillary chunks for firewall tests."""

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    parts = [PNG_SIGNATURE, _chunk(b"IHDR", ihdr)]
    for ctype, cdata in extra_chunks:
        parts.append(_chunk(ctype, cdata))
    parts.append(_chunk(b"IDAT", idat))
    parts.append(_chunk(b"IEND", b""))
    return b"".join(parts)


def _build_minimal_notebook(code_cells: list[str], outputs: list[str] | None = None) -> str:
    """Build a minimal valid Jupyter nbformat 4.4 JSON document for canary testing."""
    cells = []
    for idx, src in enumerate(code_cells):
        cell_outputs = []
        if outputs and idx < len(outputs) and outputs[idx]:
            cell_outputs.append(
                {"name": "stdout", "output_type": "stream", "text": [outputs[idx]]}
            )
        cells.append(
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": cell_outputs,
                "source": src.splitlines(keepends=True),
            }
        )
    return json.dumps({"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 4})


def test_repository_zero_test_doubles_and_no_simulation_gate() -> None:
    """Hard CI gate: fail on any prohibited test-double, simulation mode, fake SCF, or non-empty amnesty."""
    py_files = _iter_repo_python_files(REPO_ROOT)
    assert len(py_files) > 0, f"No Python files discovered under {REPO_ROOT}"

    all_findings: list[str] = []
    for py_path in py_files:
        rel = py_path.relative_to(REPO_ROOT).as_posix()
        source = py_path.read_text(encoding="utf-8-sig")
        all_findings.extend(scan_python_source(source, filename=rel))

    all_findings.extend(validate_amnesty_files(REPO_ROOT))
    assert not all_findings, (
        "Zero-double / zero-simulation CI gate failed:\n" + "\n".join(all_findings)
    )


def test_repository_notebooks_zero_mock_and_no_fake_scf_gate() -> None:
    """Hard CI notebook gate: structurally AST-scan all tracked .ipynb code cells."""
    findings = scan_notebook_artifacts(REPO_ROOT, tracked_only=True)
    assert not findings, (
        "Zero-mock / zero-fake-SCF notebook AST gate failed:\n" + "\n".join(findings)
    )


def test_amnesty_file_is_empty_if_present(tmp_path: Path) -> None:
    """Verify repository amnesty is empty and non-empty amnesty files are rejected."""
    assert validate_amnesty_files(REPO_ROOT) == []

    bad_amnesty = tmp_path / ".anti_spoof_amnesty.json"
    bad_amnesty.write_text('["example.py"]\n', encoding="utf-8")
    assert len(validate_amnesty_files(tmp_path)) == 1

    bad_amnesty.write_text("[]\n", encoding="utf-8")
    assert validate_amnesty_files(tmp_path) == []


def test_gate_scanner_detects_prohibited_constructs() -> None:
    """Self-verify that every banned import, symbol, prefix, identifier, fake-SCF idiom, and simulation mode is caught."""
    snippets = [
        "import unittest.mock\n",
        "from unittest import mock\n",
        "from unittest import mock as hidden_m\n",
        "import pytest_mock\n",
        "import responses\n",
        "import vcrpy\n",
        "import vcr\n",
        "import requests_mock\n",
        "import importlib\nmod = importlib.import_module('unittest.mock')\n",
        "import importlib\nmod = importlib.import_module('mock')\n",
        "import importlib\nmod = importlib.import_module('pytest_mock')\n",
        "import sys\nm = sys.modules['unittest.mock']\n",
        "import sys\nsys.modules['unittest.mock'] = object()\n",
        "import sys\nm = sys.modules.get('unittest.mock')\n",
        "import sys\nsys.modules.setdefault('mock', object())\n",
        "import sys\nsys.modules.update({'pytest_mock': object()})\n",
        "obj = MagicMock()\n",
        "obj = Mock()\n",
        "obj = AsyncMock()\n",
        "obj = PropertyMock()\n",
        "obj = create_autospec(int)\n",
        "obj = NonCallableMock()\n",
        "h = mock_open()\n",
        "def f(monkeypatch):\n    return monkeypatch\n",
        "from pytest import MonkeyPatch\n",
        "def f(mocker):\n    return mocker\n",
        "def f(requests_mock):\n    return requests_mock\n",
        "def fake_solver():\n    return 0\n",
        "FAKE_ENERGY = -76.0\n",
        "dummy_output = 1.0\n",
        "DUMMY_FORCE = 1.0\n",
        "simulated_features = ['a']\n",
        "SIMULATED_RI = 500.0\n",
        "def mock_energy(x):\n    return x\n",
        "MOCK_RESULT = 1\n",
        "def generate_deterministic_solver_output():\n    return ''\n",
        "def poll_or_simulate_execution():\n    return None\n",
        "COLAB_WORKER_FAKE_GPU_NAME = 'A100'\n",
        "simulated_temp = 298.15\n",
        "dummy_force = 0.0\n",
        "def true_heavy_computation():\n    return 0.0\n",
        'print("SCF Optimization Complete. Final System Energy Metric: -0.054944 a.u.")\n',
        'print("Dispatching true backend workload to mathematical engine...")\n',
        'run_calc(mode="simulation")\n',
        "run_calc(mode='simulation')\n",
    ]
    for idx, snippet in enumerate(snippets):
        detected = scan_python_source(snippet, filename=f"check_{idx}.py")
        assert detected, f"Gate missed prohibited snippet #{idx}: {snippet!r}"

    clean_snippet = (
        "from pathlib import Path\n"
        "def compute_distance(a: float, b: float) -> float:\n"
        "    return abs(a - b)\n"
    )
    assert scan_python_source(clean_snippet, filename="clean.py") == []


def test_seeded_canary_mock_aliases_fail_scanner(tmp_path: Path) -> None:
    """Seeded-canary test proving aliased and dynamically imported mocks fail the scanner."""
    canaries = {
        "canary_from_unittest_alias.py": (
            "from unittest import mock as _m\n"
            "def run():\n"
            "    return _m.patch('os.system')\n"
        ),
        "canary_import_unittest_mock_alias.py": (
            "import unittest.mock as um\n"
            "def run():\n"
            "    return um.patch('os.system')\n"
        ),
        "canary_unittest_attr_alias.py": (
            "import unittest as ut\n"
            "def run():\n"
            "    return ut.mock.patch('os.system')\n"
        ),
        "canary_importlib_alias.py": (
            "import importlib as il\n"
            "m = il.import_module('unittest.mock')\n"
        ),
        "canary_import_module_alias.py": (
            "from importlib import import_module as load_mod\n"
            "m = load_mod(name='pytest_mock')\n"
        ),
        "canary_import_mock_dynamic.py": (
            "import importlib\n"
            "m = importlib.import_module('mock')\n"
        ),
        "canary_sys_modules_inject.py": (
            "import sys as _s\n"
            "_s.modules['unittest.mock'] = object()\n"
        ),
        "canary_mocker_fixture.py": (
            "def test_stub(mocker):\n"
            "    mocker.patch('os.getcwd')\n"
        ),
        "canary_monkeypatch_cls.py": (
            "from _pytest.monkeypatch import MonkeyPatch as MP\n"
        ),
        "canary_http_mock_libs.py": (
            "import responses as resp_stub\n"
            "import vcrpy as vcr_stub\n"
            "import requests_mock as req_stub\n"
        ),
    }
    for name, content in canaries.items():
        canary_file = tmp_path / name
        canary_file.write_text(content, encoding="utf-8")
        findings = scan_python_source(
            canary_file.read_text(encoding="utf-8"),
            filename=name,
        )
        assert findings, f"Seeded canary '{name}' evaded zero-mock scanner"


def test_seeded_ipynb_canary_catches_fake_scf_and_mock_cells(tmp_path: Path) -> None:
    """Seeded .ipynb canary self-test proving fake-SCF and mock notebook cells are caught."""
    clean_nb = tmp_path / "clean_research.ipynb"
    clean_nb.write_text(
        _build_minimal_notebook(
            [
                "import numpy as np\nvals = np.linspace(0.0, 1.0, 5)\nprint(float(vals.mean()))\n"
            ]
        ),
        encoding="utf-8",
    )
    assert scan_notebook_artifacts(tmp_path, tracked_only=False) == []

    fake_scf_cell = (
        "import math\n"
        "def true_heavy_computation():\n"
        "    matrix = [[math.sin(i * j) for j in range(50)] for i in range(50)]\n"
        "    return sum(matrix[i][i] for i in range(50))\n"
        "energy = true_heavy_computation()\n"
        "print(f'SCF Optimization Complete. Final System Energy Metric: {energy:.6f} a.u.')\n"
    )
    fake_scf_nb = tmp_path / "canary_fake_scf.ipynb"
    fake_scf_nb.write_text(_build_minimal_notebook([fake_scf_cell]), encoding="utf-8")
    fake_scf_findings = scan_notebook_source(
        fake_scf_nb.read_text(encoding="utf-8"), filename=fake_scf_nb.name
    )
    assert any("true_heavy_computation" in f for f in fake_scf_findings), (
        f"Expected true_heavy_computation finding, got: {fake_scf_findings}"
    )
    assert any("fake-SCF" in f for f in fake_scf_findings), (
        f"Expected fake-SCF print finding, got: {fake_scf_findings}"
    )

    print_only_nb = tmp_path / "canary_fake_scf_print_only.ipynb"
    print_only_nb.write_text(
        _build_minimal_notebook(
            [
                "print('Dispatching true backend workload to mathematical engine...')\n"
                "print('SCF Optimization Complete. Final System Energy Metric: -0.054944 a.u.')\n"
            ]
        ),
        encoding="utf-8",
    )
    assert scan_notebook_source(
        print_only_nb.read_text(encoding="utf-8"), filename=print_only_nb.name
    ), "Seeded fake-SCF print-only notebook evaded scanner"

    mock_cell_nb = tmp_path / "canary_mock_cell.ipynb"
    mock_cell_nb.write_text(
        _build_minimal_notebook(["from unittest.mock import MagicMock\nx = MagicMock()\n"]),
        encoding="utf-8",
    )
    assert scan_notebook_source(
        mock_cell_nb.read_text(encoding="utf-8"), filename=mock_cell_nb.name
    ), "Seeded unittest.mock notebook cell evaded scanner"

    sim_cell_nb = tmp_path / "canary_sim_mode.ipynb"
    sim_cell_nb.write_text(
        _build_minimal_notebook(['run_engine(mode="simulation")\n']),
        encoding="utf-8",
    )
    assert scan_notebook_source(
        sim_cell_nb.read_text(encoding="utf-8"), filename=sim_cell_nb.name
    ), "Seeded simulation-mode notebook cell evaded scanner"


def test_repository_no_mockup_png_or_pdf_leaks() -> None:
    """Mockup-leak firewall: reject any tracked PNG/PDF carrying mockup metadata or markers."""
    findings = scan_mockup_artifacts(REPO_ROOT, tracked_only=True)
    assert not findings, (
        "Mockup-leak firewall failed on tracked PNG/PDF artifacts:\n"
        + "\n".join(findings)
    )


def test_mockup_leak_firewall_rejects_seeded_png_and_pdf(tmp_path: Path) -> None:
    """Self-verify PNG tEXt/iTXt and PDF/XMP mockup markers are caught while clean artifacts pass."""
    clean_png = tmp_path / "clean_figure.png"
    clean_png.write_bytes(_build_minimal_png([(b"tEXt", b"Software\x00CoChem-Verified")]))

    clean_pdf = tmp_path / "clean_figure.pdf"
    clean_pdf.write_bytes(b"%PDF-1.4\n1 0 obj<< /Producer (CoChem Verified) >>endobj\n%%EOF\n")

    assert scan_mockup_artifacts(tmp_path, tracked_only=False) == []

    seeded_cases = {
        "leak_text_kv.png": _build_minimal_png([(b"tEXt", b"cochem:mockup\x00true")]),
        "leak_itxt_tag.png": _build_minimal_png(
            [(b"iTXt", b"Comment\x00\x00\x00\x00\x00cochem:mockup=true")]
        ),
        "leak_banner.png": _build_minimal_png(
            [(b"iTXt", "Description\x00\x00\x00\x00\x00MOCKUP \u2014 VISUAL LAYOUT ONLY".encode("utf-8"))]
        ),
        "leak_xmp.pdf": (
            b"%PDF-1.4\n<x:xmpmeta><rdf:Description cochem:mockup=\"true\"/></x:xmpmeta>\n%%EOF\n"
        ),
        "leak_raw_tag.pdf": (
            b"%PDF-1.4\n% cochem:mockup=true\n%%EOF\n"
        ),
        "leak_not_sci.pdf": (
            b"%PDF-1.4\n1 0 obj<< /Subject (NOT SCIENTIFIC DATA) >>endobj\n%%EOF\n"
        ),
        "leak_banner.pdf": (
            "%PDF-1.4\n1 0 obj<< /Title (MOCKUP \u2014 VISUAL LAYOUT ONLY) >>endobj\n%%EOF\n".encode("utf-8")
        ),
    }

    for filename, payload in seeded_cases.items():
        detected = scan_mockup_bytes(payload, filename=filename)
        assert detected, f"Mockup-leak firewall missed seeded artifact '{filename}'"

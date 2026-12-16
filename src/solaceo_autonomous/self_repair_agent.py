"""Draft a bounded source patch for Solaceo Autonomous's self-repair workflow.

The local model receives only an explicit goal, the compact self-model, and a small set
of source/document files it selected from a path/symbol index. It returns a unified diff
as data. This module never executes candidate code or applies the patch to the checkout.

After remote candidate validation, a package is created by ``improvement_package``.
Applying that exact package is a separate owner action.
"""
from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import io
import json
import math
import os
import re
import stat
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import durable_runtime, run_provenance
from .candidate_path_policy import is_protected_candidate_path
from .planner_provider import ClaudeCodingProvider, OllamaProposalProvider, _setting
from .research_planner import PlannerError
from .self_model import build_self_model, planner_context

REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_SELECTED_FILES = 5
MAX_CATALOG_FILES = 100
MAX_CONTEXT_BYTES = 38 * 1024
MAX_FILE_BYTES = 32 * 1024
MAX_OVERSIZED_SOURCE_BYTES = 512 * 1024
MAX_SLICE_BYTES = 12 * 1024
MAX_PATCH_BYTES = 24 * 1024
MAX_PATCH_FILES = 5
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_FILES = 10_000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 128 * 1024 * 1024
ARCHIVE_ROOTS = ("src", "tests", "docs", "scripts", "config", "site", "sandbox", "benchmarks")
ARCHIVE_ROOT_FILES = ("README.md", "pyproject.toml")
EXCLUDED_ARCHIVE_PARTS = {
    ".git", ".venv", "__pycache__", ".pytest_cache", "node_modules", "improvement_packages",
    "planner_proposals", "runs", "reports", "datasets_authoring",
    "runtime_state", ".provenance.key",
}
SAFE_ENV_KEYS = {
    "SOLACEO_DATASET", "SOLACEO_HOLDOUT", "SOLACEO_LABEL_FIELD", "SOLACEO_TEXT_FIELD",
    "SOLACEO_NO_RISK_LABEL", "SOLACEO_UNSURE_LABEL",
}
EXCLUDED_MODULES = {
    "control_plane.py", "policy.json", "promotion_gate.py", "schema_validation.py", "settings.py",
    "improvement_package.py", "improvement_package.schema.json", "candidate_path_policy.py",
    "reply_tracks.py",
    "secure_runner.py", "secure_runner_preflight.py", "bounded_host_launcher.py",
    "host_candidate_watchdog.py", "host_artifact_staging.py", "evaluator_sign_report.py",
}


class SelfRepairError(ValueError):
    """A generated patch could not pass self-repair proposal checks."""


def configured_provider(choice: str = "auto") -> Any:
    """Use Claude when explicitly selected or configured; otherwise use loopback Ollama."""
    if choice not in {"auto", "claude", "local"}:
        raise SelfRepairError("Provider must be auto, claude, or local.")
    if choice == "claude" or (choice == "auto" and bool(_setting("ANTHROPIC_API_KEY"))):
        try:
            return ClaudeCodingProvider.from_project_config()
        except PlannerError as exc:
            raise SelfRepairError(str(exc)) from None
    try:
        return OllamaProposalProvider.from_project_config()
    except PlannerError as exc:
        raise SelfRepairError(str(exc)) from None


def _allowed(path: str) -> bool:
    candidate = Path(path)
    if candidate.is_absolute() or ".." in candidate.parts or candidate.as_posix() != path:
        return False
    if is_protected_candidate_path(path):
        return False
    if path in EXCLUDED_MODULES or candidate.name in EXCLUDED_MODULES:
        return False
    if any(token in candidate.name.casefold() for token in ("policy", "secret", "credential", "private_key")):
        return False
    lower_parts = [part.casefold() for part in candidate.parts]
    if (path.startswith("docs/governance/") or path.startswith("docs/reference/")
            or path.startswith("docs/reports/") or path.startswith("src/solaceo_sandbox/")
            or any(any(token in part for token in ("sandbox", "kernel", "secret", "credential"))
                   for part in lower_parts)):
        return False
    if path.startswith("tests/") and any(token in part.casefold()
                                           for part in candidate.parts[1:]
                                           for token in ("policy", "sandbox", "promotion", "improvement_package",
                                                         "control_plane", "reply_tracks")):
        return False
    return ((path.startswith("src/solaceo_autonomous/") and candidate.suffix == ".py")
            or (path.startswith("tests/") and candidate.suffix == ".py")
            or (path.startswith("docs/") and candidate.suffix == ".md")
            )


def _allowed_new(path: str, selected: list[str]) -> bool:
    """Allow a small source/test/doc addition beside a selected existing file."""
    candidate = Path(path)
    if not _allowed(path) or (REPO_ROOT / candidate).exists():
        return False
    if not any(Path(existing).parent == candidate.parent for existing in selected):
        return False
    if candidate.suffix == ".py" and candidate.name.startswith(("test_", "conftest")):
        return candidate.parent.as_posix() == "tests"
    return candidate.suffix in {".py", ".md"}


def candidate_catalog(root: Path = REPO_ROOT) -> dict[str, list[str]]:
    """Allowlisted source and docs paths with top-level symbols or headings."""
    catalog: dict[str, list[str]] = {}
    for entry in build_self_model()["knowledge_index"]["python_modules"].items():
        path, info = entry
        if _allowed(path):
            catalog[path] = info["top_level_symbols"]
    for path in sorted((root / "tests").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if _allowed(rel):
            catalog[rel] = []
    for path in sorted((root / "docs").rglob("*.md")):
        rel = path.relative_to(root).as_posix()
        if _allowed(rel):
            catalog[rel] = [line.lstrip("# ").strip() for line in path.read_text(encoding="utf-8").splitlines()
                            if line.startswith("#")][:16]
    return catalog


def _json(provider: Any, prompt: str, schema: dict[str, Any], *, max_tokens: int) -> dict[str, Any]:
    raw = provider.complete_json_text(prompt, schema, max_tokens=max_tokens,
                                      temperature=0.1, num_ctx=16384)
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        raise SelfRepairError("Local coding model did not return valid JSON.") from None
    if not isinstance(value, dict):
        raise SelfRepairError("Local coding model did not return a JSON object.")
    return value


def select_files(provider: Any, goal: str, model: dict[str, Any],
                 catalog: dict[str, list[str]], root: Path = REPO_ROOT) -> tuple[list[str], str]:
    goal_terms = {word for word in goal.casefold().replace("-", "_").replace("/", "_").split("_")
                  if len(word) >= 3}

    def relevance(item: tuple[str, list[str]]) -> tuple[int, str]:
        path, symbols = item
        haystack = " ".join((path, *symbols)).casefold().replace("-", "_").replace("/", "_")
        score = sum(1 for term in goal_terms if term in haystack)
        return (-score, path)

    ranked = sorted(catalog.items(), key=relevance)[:MAX_CATALOG_FILES]
    catalog = dict(sorted(ranked))
    paths = sorted(catalog)
    schema = {"type": "object", "properties": {
        "files": {"type": "array", "items": {"type": "string", "enum": paths},
                  "minItems": 1, "maxItems": MAX_SELECTED_FILES},
        "rationale": {"type": "string", "minLength": 12, "maxLength": 1000},
    }, "required": ["files", "rationale"], "additionalProperties": False}
    context = json.dumps({"self_model": planner_context(model), "files_and_symbols": catalog},
                         ensure_ascii=False, separators=(",", ":"))
    prompt = (
        "You are Solaceo Autonomous's candidate software engineer. Select up to five existing source, test, "
        "or documentation files that are directly relevant to the stated improvement goal. This is a "
        "general intelligence research program; Solaceo AI is only one downstream application. "
        "Choose the smallest useful file set. Do not select policy, governance, sandbox, or approval code. "
        "Return file paths only from the supplied catalog. Do not propose changes or commands yet.\n"
        "GOAL=" + json.dumps(goal) + "\nSELF_MODEL_AND_FILE_CATALOG=" + context
    )
    result = _json(provider, prompt, schema, max_tokens=1600)
    files = result.get("files")
    rationale = result.get("rationale")
    if (not isinstance(files, list) or not 1 <= len(files) <= MAX_SELECTED_FILES
            or len(set(files)) != len(files) or any(path not in catalog or not _allowed(path) for path in files)
            or not isinstance(rationale, str) or not 12 <= len(rationale.strip()) <= 1000):
        raise SelfRepairError("File-selection proposal failed local validation.")

    # Selection is semantic, but the provider context is byte-bounded. Files larger
    # than MAX_FILE_BYTES (up to MAX_OVERSIZED_SOURCE_BYTES) are kept using a reserved
    # slice budget instead of being silently omitted.
    selected: list[str] = []
    selected_bytes = 0
    omitted: list[str] = []
    for rel in files:
        path = root / rel
        if path.is_symlink() or not path.is_file():
            raise SelfRepairError(f"Selected source file is unavailable or outside the candidate allow-list: {rel}")
        size = path.stat().st_size
        if size > MAX_OVERSIZED_SOURCE_BYTES:
            omitted.append(rel)
            continue
        estimated = size if size <= MAX_FILE_BYTES else MAX_SLICE_BYTES
        remaining = MAX_CONTEXT_BYTES - selected_bytes
        if estimated > remaining:
            if remaining >= 2048:
                estimated = min(remaining, MAX_SLICE_BYTES)
            else:
                omitted.append(rel)
                continue
        selected.append(rel)
        selected_bytes += estimated
    if not selected:
        raise SelfRepairError("No selected source file fits the bounded model context.")
    if omitted:
        rationale = rationale.strip() + " Omitted files that exceed the fixed context budget: " + ", ".join(omitted)
        rationale = rationale[:1000]
    else:
        rationale = rationale.strip()
    return selected, rationale


def _extract_relevant_slices(rel: str, content: str, goal: str, max_bytes: int) -> str:
    """Return exact line-numbered slices of an oversized text/Python file relevant to ``goal``."""
    lines = content.splitlines(keepends=True)
    total_lines = len(lines)
    if total_lines == 0:
        return f"=== FILE {rel} ===\n\n=== END FILE ==="

    terms = {word for word in re.split(r"[^a-z0-9_]+", goal.casefold()) if len(word) >= 3}
    ranges: list[tuple[int, int, int]] = [(1, min(total_lines, 45), 10_000)]

    parsed_blocks: list[tuple[int, int, str]] = []
    if rel.endswith(".py"):
        try:
            tree = ast.parse(content)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    end = getattr(node, "end_lineno", node.lineno)
                    parsed_blocks.append((node.lineno, min(total_lines, end), node.name.casefold()))
                    if isinstance(node, ast.ClassDef):
                        for sub in node.body:
                            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                sub_end = getattr(sub, "end_lineno", sub.lineno)
                                parsed_blocks.append((sub.lineno, min(total_lines, sub_end), f"{node.name}.{sub.name}".casefold()))
        except SyntaxError:
            parsed_blocks = []

    if not parsed_blocks:
        step = 60
        for start in range(1, total_lines + 1, step):
            parsed_blocks.append((start, min(total_lines, start + step - 1), ""))

    scored: list[tuple[int, int, int]] = []
    for start, end, sym in parsed_blocks:
        snippet = "".join(lines[start - 1:end]).casefold()
        hits = sum(2 if term in sym else 1 for term in terms if term in snippet or term in sym)
        span = end - start + 1
        if span > 110:
            # Center around the highest-density keyword line inside large classes/blocks.
            best_line = start
            best_score = -1
            for ln in range(start, end + 1):
                line_low = lines[ln - 1].casefold()
                ls = sum(1 for term in terms if term in line_low)
                if ls > best_score:
                    best_score = ls
                    best_line = ln
            win_start = max(start, best_line - 35)
            win_end = min(end, win_start + 109)
            ranges.append((win_start, win_end, hits * 10 - (win_end - win_start) // 20))
        else:
            ranges.append((start, end, hits * 10 - span // 20))

    # Pick highest-scoring ranges within max_bytes, then merge overlapping spans in line order.
    header = f"=== FILE {rel} (sliced; total_lines={total_lines}; use exact line numbers below for @@ hunks) ===\n"
    footer = "\n=== END FILE ==="
    budget = max_bytes - len(header.encode("utf-8")) - len(footer.encode("utf-8"))
    chosen: list[tuple[int, int]] = []
    used = 0
    seen_spans: set[tuple[int, int]] = set()
    for start, end, _score in sorted(ranges, key=lambda r: (-r[2], r[0])):
        if (start, end) in seen_spans:
            continue
        seen_spans.add((start, end))
        chunk_bytes = len("".join(lines[start - 1:end]).encode("utf-8")) + 32
        if used + chunk_bytes <= budget or not chosen:
            chosen.append((start, end))
            used += chunk_bytes

    merged: list[tuple[int, int]] = []
    for start, end in sorted(chosen):
        if merged and start <= merged[-1][1] + 2:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    chunks: list[str] = []
    for start, end in merged:
        body = "".join(lines[start - 1:end])
        if body.endswith("\n"):
            body = body[:-1]
        chunks.append(f"--- LINES {start}-{end} ---\n{body}")
    rendered = header + "\n".join(chunks) + footer
    while len(rendered.encode("utf-8")) > max_bytes and len(chunks) > 1:
        chunks.pop()
        rendered = header + "\n".join(chunks) + footer
    if len(rendered.encode("utf-8")) > max_bytes:
        rendered = rendered.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
    return rendered


def _numbered_chunks(rel: str, content: str, chunk_lines: int = 60) -> str:
    """Render an unsliced file with exact ``--- LINES a-b ---`` anchors for diff hunks."""
    lines = content.splitlines(keepends=True)
    total_lines = len(lines)
    if total_lines == 0:
        return f"=== FILE {rel} ===\n\n=== END FILE ==="
    chunks: list[str] = []
    for start in range(1, total_lines + 1, chunk_lines):
        end = min(total_lines, start + chunk_lines - 1)
        body = "".join(lines[start - 1:end])
        if body.endswith("\n"):
            body = body[:-1]
        chunks.append(f"--- LINES {start}-{end} ---\n{body}")
    return (
        f"=== FILE {rel} (total_lines={total_lines}; use exact line numbers below for @@ hunks) ===\n"
        + "\n".join(chunks)
        + "\n=== END FILE ==="
    )


def source_context(root: Path, paths: list[str], *, goal: str = "") -> str:
    parts: list[str] = []
    total = 0
    for idx, rel in enumerate(paths):
        path = root / rel
        if not _allowed(rel) or path.is_symlink() or not path.is_file():
            raise SelfRepairError(f"Selected source file is unavailable or outside the candidate allow-list: {rel}")
        data = path.read_bytes()
        if len(data) > MAX_OVERSIZED_SOURCE_BYTES:
            raise SelfRepairError(f"Selected file exceeds {MAX_OVERSIZED_SOURCE_BYTES} bytes: {rel}")
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            raise SelfRepairError(f"Selected file is not UTF-8 text: {rel}") from None
        remaining_files = len(paths) - idx - 1
        reserve = min(remaining_files * 2048, MAX_CONTEXT_BYTES // 2)
        available = MAX_CONTEXT_BYTES - total - reserve
        chunked = _numbered_chunks(rel, content) if len(data) <= MAX_FILE_BYTES else ""
        if chunked and len(chunked.encode("utf-8")) <= available:
            block = chunked
        else:
            slice_budget = min(MAX_SLICE_BYTES, MAX_CONTEXT_BYTES - total)
            if slice_budget < 1024:
                raise SelfRepairError("Selected source context exceeds the bounded prompt size.")
            block = _extract_relevant_slices(rel, content, goal, slice_budget)
        total += len(block.encode("utf-8"))
        if total > MAX_CONTEXT_BYTES + 512:
            raise SelfRepairError("Selected source context exceeds the bounded prompt size.")
        parts.append(block)
    return "\n\n".join(parts)


def validate_patch(value: dict[str, Any], selected: list[str]) -> dict[str, Any]:
    required = {"patch", "summary", "rationale", "risks", "rollback"}
    if set(value) != required:
        raise SelfRepairError("Patch response fields do not match the required schema.")
    patch = value["patch"]
    if not isinstance(patch, str) or not patch.strip():
        raise SelfRepairError("Patch is empty.")
    if not patch.endswith("\n"):
        patch += "\n"
        value["patch"] = patch
    if len(patch.encode("utf-8")) > MAX_PATCH_BYTES:
        raise SelfRepairError(f"Patch exceeds the {MAX_PATCH_BYTES} byte limit.")
    lines = patch.splitlines()
    if not any(line.startswith("@@ ") for line in lines):
        raise SelfRepairError("Patch is missing unified diff hunk headers (@@ ... @@).")
    names: set[str] = set()
    for line in lines:
        if line.startswith(("+++ ", "--- ")):
            token = line[4:].strip().split("\t", 1)[0]
            if token == "/dev/null":
                continue
            if not (token.startswith("a/") or token.startswith("b/")):
                raise SelfRepairError("Patch contains a non-relative or malformed file path.")
            rel = token[2:]
            if not _allowed(rel):
                raise SelfRepairError(f"Patch targets a protected or unsupported path: {rel}")
            names.add(rel)
    additions = names - set(selected)
    if (not names or len(names) > MAX_PATCH_FILES or len(additions) > 1
            or any(not _allowed_new(path, selected) for path in additions)):
        raise SelfRepairError("Patch must touch selected files or add an allowed file beside one (up to five).")
    for key, limit in (("summary", 500), ("rationale", 2000), ("risks", 2000), ("rollback", 1000)):
        text = value[key]
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > limit:
            raise SelfRepairError(f"Invalid {key} field in patch proposal.")
        value[key] = text.strip()
    value["patch_sha256"] = hashlib.sha256(patch.encode("utf-8")).hexdigest()
    value["changed_paths"] = sorted(names)
    return value


def _effect_target(root: Path, target: str) -> str:
    """Only allow an explicit, existing, eligible source module as the experiment target."""
    if (not isinstance(target, str) or not target.startswith("src/solaceo_autonomous/")
            or not _allowed(target) or (root / target).resolve() != root.resolve() / target
            or not (root / target).is_file()):
        raise SelfRepairError("The effect target must be an existing eligible Python source module.")
    return target


def _strip_docstrings(tree: ast.Module) -> ast.Module:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if ast.get_docstring(node, clean=False) is not None:
                node.body = node.body[1:]
    return tree


def _code_fingerprint(source: str) -> str:
    """Ignore formatting, comments and docstrings. A difference still needs measurement."""
    return ast.dump(_strip_docstrings(ast.parse(source)), include_attributes=False)


def _has_reachable_code_change(before: str, after: str) -> bool:
    """Require an existing definition or top-level statement to change, not just dead code."""
    before_tree = _strip_docstrings(ast.parse(before))
    after_tree = _strip_docstrings(ast.parse(after))
    if ast.dump(before_tree, include_attributes=False) == ast.dump(after_tree, include_attributes=False):
        return False

    def _split(tree: ast.Module) -> tuple[dict[str, str], list[str]]:
        defs: dict[str, str] = {}
        stmts: list[str] = []
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defs[stmt.name] = ast.dump(stmt, include_attributes=False)
            else:
                stmts.append(ast.dump(stmt, include_attributes=False))
        return defs, stmts

    before_defs, before_stmts = _split(before_tree)
    after_defs, after_stmts = _split(after_tree)
    if before_stmts != after_stmts:
        return True
    return any(after_defs.get(name) != dump for name, dump in before_defs.items())


def _match_hunk_with_blank_flex(
    file_lines: list[str], body: list[str], cursor: int
) -> tuple[int, int, list[str]] | None:
    """Match ``body`` uniquely in ``file_lines[cursor:]``, tolerating 1-vs-2 blank context lines."""
    old_block = [b[1:] for b in body if b.startswith((" ", "-"))]
    if not old_block:
        return None
    n_old = len(old_block)
    exact = [
        pos for pos in range(cursor, len(file_lines) - n_old + 1)
        if file_lines[pos:pos + n_old] == old_block
    ]
    if len(exact) == 1:
        return exact[0], n_old, body
    if exact:
        return None

    # Allow blank context lines (" ") to absorb collapsed PEP 8 blank lines in file_lines.
    nonblank_old = [line for line in old_block if line != ""]
    if not nonblank_old:
        return None
    candidates: list[tuple[int, int, list[str]]] = []
    for start in range(cursor, len(file_lines)):
        if file_lines[start] != old_block[0]:
            continue
        fi = start
        rebuilt: list[str] = []
        ok = True
        for b in body:
            if b.startswith(("+", "\\")):
                rebuilt.append(b)
                continue
            text = b[1:]
            if b.startswith("-") or text != "":
                while b.startswith(" ") and fi < len(file_lines) and file_lines[fi] == "":
                    rebuilt.append(" ")
                    fi += 1
                if fi >= len(file_lines) or file_lines[fi] != text:
                    ok = False
                    break
                rebuilt.append(b)
                fi += 1
            else:
                if fi < len(file_lines) and file_lines[fi] == "":
                    while fi < len(file_lines) and file_lines[fi] == "":
                        rebuilt.append(" ")
                        fi += 1
                else:
                    ok = False
                    break
        if ok:
            candidates.append((start, fi - start, rebuilt))
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    if len({start + span for start, span, _ in candidates}) == 1:
        return min(candidates, key=lambda item: item[1])
    return None


def _realign_hunk_headers(root: Path, patch_text: str) -> str | None:
    """Recompute ``@@`` hunk line numbers/counts when every hunk's old lines match uniquely."""
    lines = patch_text.splitlines()
    out: list[str] = []
    i = 0
    changed_any = False
    while i < len(lines):
        line = lines[i]
        if line.startswith("diff --git "):
            out.append(line)
            i += 1
            old_rel: str | None = None
            new_rel: str | None = None
            while i < len(lines) and not lines[i].startswith(("@@ ", "diff --git ")):
                hdr = lines[i]
                if hdr.startswith("--- a/"):
                    old_rel = hdr[6:].split("\t", 1)[0]
                elif hdr.startswith("--- /dev/null"):
                    old_rel = None
                elif hdr.startswith("+++ b/"):
                    new_rel = hdr[6:].split("\t", 1)[0]
                out.append(hdr)
                i += 1
            if old_rel is None or new_rel is None or old_rel != new_rel:
                return None
            target_path = root / old_rel
            if target_path.is_symlink() or not target_path.is_file():
                return None
            file_lines = target_path.read_text(encoding="utf-8").splitlines()
            cursor = 0
            delta = 0
            while i < len(lines) and lines[i].startswith("@@ "):
                hunk_hdr = lines[i]
                i += 1
                body: list[str] = []
                while i < len(lines) and not lines[i].startswith(("@@ ", "diff --git ")):
                    if lines[i] == "":
                        body.append(" ")
                        changed_any = True
                    elif lines[i].startswith((" ", "-", "+", "\\")):
                        body.append(lines[i])
                    else:
                        return None
                    i += 1
                matched = _match_hunk_with_blank_flex(file_lines, body, cursor)
                if matched is None:
                    return None
                pos, n_old, rebuilt_body = matched
                if rebuilt_body != body:
                    changed_any = True
                n_new = sum(1 for b in rebuilt_body if b.startswith((" ", "+")))
                cursor = pos + n_old
                old_start = pos + 1
                new_start = pos + 1 + delta
                new_hdr = f"@@ -{old_start},{n_old} +{new_start},{n_new} @@"
                if new_hdr != hunk_hdr:
                    changed_any = True
                delta += n_new - n_old
                out.append(new_hdr)
                out.extend(rebuilt_body)
            continue
        out.append(line)
        i += 1
    if not changed_any:
        return None
    return "\n".join(out) + "\n"


def _local_patch_preflight(root: Path, patch_data: dict[str, Any], *,
                           effect_target: str | None = None) -> str | None:
    """Dry-run `git apply --check` and Python AST parse in a temp copy without touching `root`."""
    changed = [str(p) for p in patch_data.get("changed_paths", [])]
    if effect_target is not None:
        _effect_target(root, effect_target)
        if effect_target not in changed:
            return f"Missing required source change in {effect_target}. Tests alone cannot affect this metric."
    if not changed:
        return None
    with tempfile.TemporaryDirectory(prefix="solaceo-preflight-") as tmp:
        tmp_root = Path(tmp)
        for rel in changed:
            src = root / rel
            if src.is_symlink() or not src.is_file():
                continue
            dst = tmp_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        diff_path = tmp_root / "candidate.diff"
        diff_path.write_text(patch_data["patch"], encoding="utf-8")
        check = subprocess.run(
            ["git", "apply", "--check", "--whitespace=error", str(diff_path)],
            cwd=tmp_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if check.returncode != 0:
            return (check.stderr or check.stdout or "git apply --check failed").strip()[:1200]
        applied = subprocess.run(
            ["git", "apply", str(diff_path)],
            cwd=tmp_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if applied.returncode != 0:
            return (applied.stderr or applied.stdout or "git apply failed").strip()[:1200]
        for rel in changed:
            if rel.endswith(".py"):
                patched_file = tmp_root / rel
                if patched_file.is_file():
                    try:
                        after = patched_file.read_text(encoding="utf-8")
                        ast.parse(after, filename=rel)
                        if rel == effect_target:
                            before = (root / rel).read_text(encoding="utf-8")
                            if not _has_reachable_code_change(before, after):
                                return f"No reachable executable code changed in {rel}. Change existing behavior."
                    except SyntaxError as exc:
                        return f"SyntaxError in {rel} line {exc.lineno}: {exc.msg}"
    return None


def _compile_edits_to_patch(
    root: Path, raw: dict[str, Any], selected: list[str]
) -> tuple[dict[str, Any] | None, str | None]:
    """Convert structured ``edits`` into an exact ``git diff`` via ``difflib``."""
    required = {"edits", "summary", "rationale", "risks", "rollback"}
    if set(raw) != required:
        raise SelfRepairError("Edit response fields do not match the required schema.")
    edits = raw.get("edits")
    if not isinstance(edits, list) or not 1 <= len(edits) <= 10:
        raise SelfRepairError("Edit proposal must contain 1 to 10 file edits.")

    by_path: dict[str, list[tuple[str, str]]] = {}
    for item in edits:
        if not isinstance(item, dict) or set(item) != {"path", "old_text", "new_text"}:
            raise SelfRepairError("Each edit must have path, old_text, and new_text.")
        rel = item["path"]
        old_text = item["old_text"]
        new_text = item["new_text"]
        if not isinstance(rel, str) or not isinstance(old_text, str) or not isinstance(new_text, str):
            raise SelfRepairError("Edit path, old_text, and new_text must be strings.")
        if not _allowed(rel):
            raise SelfRepairError(f"Patch targets a protected or unsupported path: {rel}")
        by_path.setdefault(rel, []).append((old_text, new_text))

    names = set(by_path)
    additions = names - set(selected)
    if (not names or len(names) > MAX_PATCH_FILES or len(additions) > 1
            or any(not _allowed_new(path, selected) for path in additions)):
        raise SelfRepairError("Patch must touch selected files or add an allowed file beside one (up to five).")

    diffs: list[str] = []
    for rel, file_edits in by_path.items():
        path = root / rel
        if path.is_symlink():
            raise SelfRepairError(f"Selected source file is a symlink: {rel}")
        if not path.exists():
            if len(file_edits) != 1 or file_edits[0][0] != "" or not file_edits[0][1].strip():
                return None, f"New file {rel} requires a single edit with empty old_text and non-empty new_text."
            new_content = file_edits[0][1]
            if not new_content.endswith("\n"):
                new_content += "\n"
            hunks = list(difflib.unified_diff(
                [], new_content.splitlines(keepends=True),
                fromfile="/dev/null", tofile=f"b/{rel}",
            ))
            diffs.append(f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n" + "".join(hunks))
            continue

        before = path.read_text(encoding="utf-8")
        after = before
        for old_text, new_text in file_edits:
            if not old_text or old_text == new_text:
                return None, f"Edit for {rel} must replace a non-empty old_text with changed new_text."
            count = after.count(old_text)
            if count != 1:
                return None, f"old_text in {rel} matched {count} times; copy an exact unique snippet from SOURCE_CONTEXT."
            after = after.replace(old_text, new_text, 1)
        if after and not after.endswith("\n"):
            after += "\n"
        hunks = list(difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile=f"a/{rel}", tofile=f"b/{rel}",
        ))
        if not hunks:
            return None, f"No line changes generated for {rel}."
        diffs.append(f"diff --git a/{rel} b/{rel}\n" + "".join(hunks))

    patch_text = "".join(diffs)
    return {
        "patch": patch_text,
        "summary": raw["summary"],
        "rationale": raw["rationale"],
        "risks": raw["risks"],
        "rollback": raw["rollback"],
    }, None


def draft_patch(provider: Any, goal: str, model: dict[str, Any],
                files: list[str], selection_rationale: str, root: Path = REPO_ROOT,
                feedback: str = "", *, local_preflight: bool = True, effect_target: str | None = None) -> dict[str, Any]:
    if effect_target is not None:
        if _effect_target(root, effect_target) not in files:
            raise SelfRepairError("Required effect target was not selected.")
        goal += f" Change executable code in {effect_target}. A test-only change cannot affect the metric."
    context = source_context(root, files, goal=goal)
    schema = {"type": "object", "properties": {
        "summary": {"type": "string", "minLength": 12, "maxLength": 500},
        "rationale": {"type": "string", "minLength": 12, "maxLength": 2000},
        "risks": {"type": "string", "minLength": 12, "maxLength": 2000},
        "rollback": {"type": "string", "minLength": 12, "maxLength": 1000},
        "edits": {
            "type": "array",
            "minItems": 1,
            "maxItems": 10,
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["path", "old_text", "new_text"],
                "additionalProperties": False,
            },
        },
    }, "required": ["summary", "rationale", "risks", "rollback", "edits"], "additionalProperties": False}
    prompt = (
        "Propose one minimal source-code improvement using exact search-and-replace `edits` only. Do not execute commands, "
        "edit files directly, change policy/governance/approval/sandbox controls, or target any path "
        "outside the selected files, except you may add at most one new source, test, or documentation "
        "file in the same directory as a selected file (with `old_text: \"\"`). Preserve Solaceo Autonomous's role as the general intelligence "
        "research program and Solaceo AI as a separate downstream mental-health application. "
        "The resulting diff is untrusted and will be checked and run in a separate network-blocked disposable "
        "candidate. For each edit, copy `old_text` verbatim from SOURCE_CONTEXT (unique, minimal snippet—never copy an entire file) "
        "and provide `new_text`. Keep summary/rationale/risks/rollback to 1-2 concise sentences each, "
        "include concise unit tests in selected test files when useful, and be honest about risks and rollback. Do not claim tests were run.\n"
        "GOAL=" + json.dumps(goal) + "\nSELF_MODEL=" + json.dumps(planner_context(model), ensure_ascii=False)
        + "\nSELECTED_FILES=" + json.dumps(files) + "\nFILE_SELECTION_RATIONALE="
        + json.dumps(selection_rationale) + "\nSOURCE_CONTEXT=\n" + context
    )
    if feedback:
        prompt += "\nPRIOR_VALIDATION_FEEDBACK=" + json.dumps(feedback[:6000], ensure_ascii=False)
    from . import improvement_package

    err: str | None = None
    for attempt in range(2):
        budget_tokens = 12000 if attempt == 0 else 16000
        try:
            raw_proposal = _json(provider, prompt, schema, max_tokens=budget_tokens)
        except PlannerError as exc:
            if attempt == 0 and "output limit" in str(exc).casefold():
                prompt += "\nLOCAL_PREFLIGHT_ERROR=" + json.dumps(
                    "Your prior JSON response hit the output token limit. Emit smaller edits and 1-sentence fields.",
                    ensure_ascii=False,
                )
                continue
            raise
        if "edits" in raw_proposal:
            compiled, compile_err = _compile_edits_to_patch(root, raw_proposal, files)
            if compile_err is not None or compiled is None:
                err = compile_err or "Could not compile edits into a patch."
                if attempt == 0:
                    prompt += "\nLOCAL_PREFLIGHT_ERROR=" + json.dumps(err, ensure_ascii=False)
                    continue
                raise SelfRepairError(f"Corrected patch failed local preflight: {err}")
            raw_proposal = compiled
        validated = validate_patch(raw_proposal, files)
        # Header and policy validation always applies, even when a caller
        # explicitly disables the optional local Git and AST dry run.
        try:
            paths = improvement_package._patch_paths(root, validated["patch"])
        except improvement_package.ImprovementPackageError as exc:
            raise SelfRepairError(f"Patch failed package checks: {exc}") from None
        if sorted(paths) != validated["changed_paths"]:
            raise SelfRepairError("Patch headers disagree with the selected candidate paths.")
        if any(len(validated[key]) < 12 for key in ("summary", "rationale", "rollback")):
            raise SelfRepairError("Patch summary, rationale and rollback each require at least 12 characters.")
        if effect_target is not None:
            err = _local_patch_preflight(root, validated, effect_target=effect_target)
        else:
            err = _local_patch_preflight(root, validated) if local_preflight else None
        if err and (local_preflight or effect_target is not None) and "SyntaxError" not in err and "Missing required source" not in err and "No reachable executable code" not in err:
            realigned = _realign_hunk_headers(root, validated["patch"])
            if realigned is not None:
                candidate = dict(validated)
                candidate["patch"] = realigned
                candidate["patch_sha256"] = hashlib.sha256(realigned.encode("utf-8")).hexdigest()
                recheck = (
                    _local_patch_preflight(root, candidate, effect_target=effect_target)
                    if effect_target is not None
                    else _local_patch_preflight(root, candidate)
                )
                if not recheck:
                    return candidate
                err = recheck
        if not err:
            return validated
        if attempt == 0:
            prompt += "\nLOCAL_PREFLIGHT_ERROR=" + json.dumps(
                f"Your diff failed local git apply / AST preflight BEFORE Modal: {err}. "
                "Fix the @@ hunk line numbers and exact context lines from SOURCE_CONTEXT.",
                ensure_ascii=False,
            )
    raise SelfRepairError(f"Corrected patch failed local preflight: {err}")


def prepare(goal: str | None = None, *, provider: Any | None = None,
            root: Path = REPO_ROOT) -> dict[str, Any]:
    """Generate a patch proposal only; never execute candidate code or apply changes."""
    model = build_self_model()
    target = goal or model["program_level_priority"]["goal"]
    if not isinstance(target, str) or not 12 <= len(target.strip()) <= 1000:
        raise SelfRepairError("Goal must be 12 to 1000 characters.")
    provider = provider or configured_provider()
    catalog = candidate_catalog(root)
    files, rationale = select_files(provider, target, model, catalog)
    patch = draft_patch(provider, target, model, files, rationale, root)
    usage = provider.budget_report() if hasattr(provider, "budget_report") else None
    return {
        "status": "awaiting_remote_validation",
        "model_provider": getattr(provider, "provider_id", "unknown"),
        "goal": target.strip(), "selected_paths": files,
        "selection_rationale": rationale, "summary": patch["summary"],
        "rationale": patch["rationale"], "risks": patch["risks"],
        "rollback": patch["rollback"], "patch": patch["patch"],
        "patch_sha256": patch["patch_sha256"], "changed_paths": patch["changed_paths"],
        "self_model_sha256": hashlib.sha256(json.dumps(model, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "scorecard_sha256": model["evidence"]["scorecard_sha256"],
        "execution_enabled": False,
        "approval_required_to_apply": True,
        **({"claude_api_usage": usage} if usage is not None else {}),
    }


def build_source_archive(root: Path = REPO_ROOT) -> tuple[bytes, str]:
    """Create a bounded source/test snapshot without git metadata, secrets, or model weights."""
    try:
        from .test_set_ledger import ledger

        data_statuses = {row["dataset_id"]: row["status"]
                         for row in ledger(root / "src" / "solaceo_autonomous")}
    except (OSError, ValueError, KeyError, TypeError):
        # If the evidence ledger cannot be read, omit all dataset payloads below.
        data_statuses = {}
    entries: list[Path] = []
    for name in ARCHIVE_ROOT_FILES:
        path = root / name
        if path.is_symlink():
            raise SelfRepairError(f"Source snapshot contains a symlink: {name}")
        if path.is_file():
            entries.append(path)
    total = 0
    for name in ARCHIVE_ROOTS:
        base = root / name
        if base.is_symlink():
            raise SelfRepairError(f"Source snapshot root is a symlink: {name}")
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            relative = path.relative_to(root)
            if any(part in EXCLUDED_ARCHIVE_PARTS for part in relative.parts):
                continue
            if relative.parts[0] == "site" and relative.as_posix() != "site/neural/brain.js":
                continue
            if relative.parts[0] == "benchmarks" and (
                    (len(relative.parts) > 1 and relative.parts[1] == "results")
                    or "held_back" in path.name.casefold()
                    or "holdout" in path.name.casefold()):
                continue
            if (relative.parts[:3] == ("src", "solaceo_autonomous", "datasets")
                    and path.suffix == ".jsonl"):
                dataset_id = path.name.removesuffix(".jsonl")
                if data_statuses.get(dataset_id) not in {"development", "exposed", "used for selection"}:
                    continue
            if path.is_symlink():
                raise SelfRepairError(f"Source snapshot contains a symlink: {relative.as_posix()}")
            if not path.is_file():
                continue
            lower_name = path.name.casefold()
            sensitive_name_tokens = ("secret", "credential", "private_key", "api_key", "token", "password")
            sensitive_dirs = {"secrets", "credentials", "private_keys", ".ssh"}
            relative_name = relative.as_posix()
            if path.suffix.casefold() == ".env":
                if relative_name != "config/solaceo-loop.env":
                    continue
                env_keys = set()
                for line in path.read_text(encoding="utf-8").splitlines():
                    stripped = line.strip()
                    if stripped and not stripped.startswith("#") and "=" in stripped:
                        env_keys.add(stripped.split("=", 1)[0].strip())
                if not env_keys.issubset(SAFE_ENV_KEYS):
                    continue
            if (path.name.startswith(".env") or path.name == "solaceo.toml"
                    or path.name == ".provenance.key"
                    or any(token in lower_name for token in sensitive_name_tokens)
                    or any(part.casefold() in sensitive_dirs for part in relative.parts)
                    or path.suffix.lower() in
                    {".pt", ".safetensors", ".pem", ".key", ".p12", ".pfx", ".p8", ".crt", ".jks"}):
                continue
            size = path.stat().st_size
            total += size
            if total > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                raise SelfRepairError("Source snapshot exceeds the uncompressed size limit.")
            entries.append(path)
            if len(entries) > MAX_ARCHIVE_FILES:
                raise SelfRepairError("Source snapshot contains too many files.")
    buffer = io.BytesIO()
    model_root = root / "models"
    if model_root.is_symlink():
        raise SelfRepairError("Source snapshot contains a symlink: models")
    model_configs = [path for path in model_root.glob("*.json") if path.is_file() and not path.is_symlink()
                     and not any(token in path.name.casefold() for token in
                                 ("secret", "credential", "private_key", "api_key", "token", "password"))]
    entries.extend(model_configs)
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(entries, key=lambda item: item.relative_to(root).as_posix()):
            info = zipfile.ZipInfo(path.relative_to(root).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    data = buffer.getvalue()
    if len(data) > MAX_ARCHIVE_BYTES:
        raise SelfRepairError("Compressed source snapshot exceeds the Modal input limit.")
    return data, hashlib.sha256(data).hexdigest()


def _archive_tree_sha256(snapshot: bytes) -> str:
    """Hash the tree extracted from our source archive using the Modal runner's format."""
    directories: set[str] = set()
    files: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(snapshot), mode="r") as archive:
            for info in archive.infolist():
                name = info.filename[:-1] if info.is_dir() and info.filename.endswith("/") else info.filename
                path = Path(name)
                if (not name or path.is_absolute() or ".." in path.parts or "\\" in name
                        or any(part in {"", "."} for part in name.split("/"))):
                    raise SelfRepairError("Source archive contains an unsafe path.")
                parents = Path(name).parents
                for parent in parents:
                    if parent.as_posix() != ".":
                        directories.add(parent.as_posix())
                if info.is_dir():
                    directories.add(name)
                else:
                    files[name] = archive.read(info)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise SelfRepairError(f"Could not inspect source archive: {type(exc).__name__}.") from None

    digest = hashlib.sha256()
    names = sorted(directories | set(files))
    for name in names:
        encoded = name.encode("utf-8")
        digest.update(b"D" if name in directories else b"F")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        if name in files:
            data = files[name]
            digest.update(len(data).to_bytes(8, "big"))
            digest.update(data)
    return digest.hexdigest()


def validate_on_modal(snapshot: bytes, patch: str, *, root: Path = REPO_ROOT) -> dict[str, Any]:
    """Call the dedicated network-blocked Modal worker; never run candidate code locally."""
    runner = root / "scripts" / "modal" / "solaceo_self_repair_runner.py"
    if not runner.is_file():
        raise SelfRepairError("The dedicated Modal self-repair validator is missing.")
    with tempfile.TemporaryDirectory(prefix="solaceo-self-repair-") as temporary:
        temp = Path(temporary)
        snapshot_path = temp / "source.zip"
        patch_path = temp / "candidate.diff"
        report_path = temp / "validation.json"
        snapshot_path.write_bytes(snapshot)
        patch_path.write_text(patch, encoding="utf-8")
        command = ["modal", "run", str(runner), "--source-archive", str(snapshot_path),
                   "--patch-file", str(patch_path), "--out", str(report_path)]
        try:
            completed = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                       timeout=1200, check=False, shell=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SelfRepairError(f"Modal candidate validation could not complete: {type(exc).__name__}.") from None
        if not report_path.is_file():
            detail = completed.stderr[-1000:].strip()
            raise SelfRepairError("Modal validator returned no report. " + detail)
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise SelfRepairError("Modal validator report is not valid JSON.") from None
        if not isinstance(report, dict):
            raise SelfRepairError("Modal validator report must be a JSON object.")
        if completed.returncode != 0:
            report["modal_cli_returncode"] = completed.returncode
        expected_archive_sha = hashlib.sha256(snapshot).hexdigest()
        expected_patch_sha = hashlib.sha256(patch.encode("utf-8")).hexdigest()
        if report.get("archive_sha256") != expected_archive_sha:
            raise SelfRepairError("Modal report does not match the submitted source archive.")
        if report.get("patch_sha256") != expected_patch_sha:
            raise SelfRepairError("Modal report does not match the submitted candidate patch.")
        if not isinstance(report.get("base_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", report["base_sha256"]):
            raise SelfRepairError("Modal report is missing a valid source-tree digest.")
        if report["base_sha256"] != _archive_tree_sha256(snapshot):
            raise SelfRepairError("Modal report source-tree digest does not match the submitted archive.")
        report["runner"] = "Modal restricted function, outbound network blocked"
        return report


def _validation_record(report: dict[str, Any]) -> dict[str, Any]:
    def details(item: Any) -> str:
        if not isinstance(item, dict):
            return "No result returned."
        text = (str(item.get("stdout", "")) + "\n" + str(item.get("stderr", ""))).strip()
        return text[-1700:] or f"returncode={item.get('returncode')}; timed_out={item.get('timed_out')}"

    validations = report.get("validations")
    if not isinstance(validations, dict):
        validations = {}
    required_validations = {"compileall", "pytest"}
    checks = []
    validation_items = [(name, validations.get(name)) for name in sorted(required_validations)]
    for name, item in [("git_apply_check", report.get("patch_check")),
                       ("git_apply", report.get("patch_apply")), *validation_items]:
        command_ok = (isinstance(item, dict) and type(item.get("returncode")) is int
                      and item["returncode"] == 0 and item.get("timed_out", False) is False
                      and item.get("ok", True) is True)
        status = "passed" if command_ok else "failed"
        checks.append({"name": name, "status": status, "details": details(item)})
    cli_code = report.get("modal_cli_returncode", 0)
    all_passed = (report.get("ok") is True and not report.get("errors")
                  and type(cli_code) is int and cli_code == 0
                  and set(validations) == required_validations
                  and all(check["status"] == "passed" for check in checks))
    encoded = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    record = {
        "status": "passed" if all_passed else "failed",
        "checks": checks,
        "runner": report.get("runner", "Modal restricted function, outbound network blocked"),
        "run_id": (report.get("patch_sha256") or "unknown")[:32],
        "report_sha256": hashlib.sha256(encoded).hexdigest(),
        "base_sha256": report.get("base_sha256"),
        "archive_sha256": report.get("archive_sha256"),
    }
    return run_provenance.sign_payload(record)


def prepare_validated(goal: str | None = None, *, provider: Any | None = None,
                      root: Path = REPO_ROOT, max_attempts: int = 2, effect_target: str | None = None) -> dict[str, Any]:
    """Draft, validate remotely, repair once from failures, and stage a review package."""
    if not 1 <= max_attempts <= 2:
        raise SelfRepairError("Self-repair retries must be between one and two.")
    if effect_target is not None:
        _effect_target(root, effect_target)
    model = build_self_model()
    target = goal or model["program_level_priority"]["goal"]
    provider = provider or configured_provider()
    catalog = candidate_catalog(root)
    files, selection_rationale = select_files(provider, target, model, catalog)
    if effect_target is not None and effect_target not in files:
        files = [effect_target, *files[:MAX_SELECTED_FILES - 1]]
        selection_rationale += f" Operator required {effect_target}."
    snapshot, archive_sha = build_source_archive(root)
    attempts: list[dict[str, Any]] = []
    feedback = ""
    last_patch: dict[str, Any] | None = None
    last_validation: dict[str, Any] | None = None
    for attempt_number in range(1, max_attempts + 1):
        last_patch = draft_patch(provider, target, model, files, selection_rationale, root,
                                 feedback=feedback,
                                 **({"effect_target": effect_target} if effect_target is not None else {}))
        last_validation = validate_on_modal(snapshot, last_patch["patch"], root=root)
        if last_validation.get("archive_sha256") != archive_sha:
            raise SelfRepairError("Modal validation result is not bound to the submitted source archive.")
        if last_validation.get("patch_sha256") != last_patch["patch_sha256"]:
            raise SelfRepairError("Modal validation result is not bound to the exact candidate patch.")
        normalized = _validation_record(last_validation)
        attempts.append({"attempt": attempt_number, "patch_sha256": last_patch["patch_sha256"],
                         "validation_status": normalized["status"],
                         "report_sha256": normalized["report_sha256"]})
        if normalized["status"] == "passed":
            from . import improvement_package

            created = improvement_package.create_package(
                root,
                last_patch["patch"],
                {
                    "summary": last_patch["summary"],
                    "rationale": (last_patch["rationale"] + "\n\nFile selection: " + selection_rationale)[:8000],
                    "evidence": [
                        f"Coding model provider: {getattr(provider, 'provider_id', 'unknown')}",
                        f"Self-model SHA-256: {hashlib.sha256(json.dumps(model, sort_keys=True, separators=(',', ':')).encode()).hexdigest()}",
                        f"Scorecard SHA-256: {model['evidence']['scorecard_sha256']}",
                        f"Modal source archive SHA-256: {archive_sha}",
                        *(f"Prior failed attempt SHA-256: {row['patch_sha256']}" for row in attempts[:-1]),
                    ],
                    "risks": [last_patch["risks"]],
                    "rollback": last_patch["rollback"],
                },
                normalized,
            )
            return {"status": "awaiting_owner_approval", "package": created,
                    "model_provider": getattr(provider, "provider_id", "unknown"),
                    "summary": last_patch["summary"], "rationale": last_patch["rationale"],
                    "risks": last_patch["risks"], "attempts": attempts,
                    "approval_required_to_apply": True,
                    **({"claude_api_usage": provider.budget_report()}
                       if hasattr(provider, "budget_report") else {})}
        feedback = ("Your prior patch failed the fixed, network-blocked validation. Keep the same selected files, "
                    "address these results, and return one corrected unified diff. Failure report: "
                    + json.dumps(last_validation, ensure_ascii=False)[:6000])

    return {"status": "candidate_rejected", "goal": target, "selected_paths": files,
            "patch_sha256": last_patch["patch_sha256"] if last_patch else None,
            "validation": _validation_record(last_validation or {}), "attempts": attempts,
            "approval_required_to_apply": False,
            "message": "The candidate failed validation; no apply-approval package was created.",
            **({"claude_api_usage": provider.budget_report()}
               if hasattr(provider, "budget_report") else {})}


def prepare_validated_durable(
    goal: str | None = None,
    *,
    task_id: str | None = None,
    provider: Any | None = None,
    root: Path = REPO_ROOT,
    state_dir: Path = durable_runtime.DEFAULT_STATE_DIR,
    max_attempts: int = 2,
    stop_after_steps: int | None = None,
    effect_target: str | None = None,
) -> dict[str, Any]:
    """Run ``prepare_validated`` as a checkpointed, resumable durable step plan."""
    if not 1 <= max_attempts <= 2:
        raise SelfRepairError("Self-repair retries must be between one and two.")
    if effect_target is not None:
        _effect_target(root, effect_target)
    model = build_self_model()
    target = goal or model["program_level_priority"]["goal"]
    provider = provider or configured_provider()
    catalog = candidate_catalog(root)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tid = task_id or f"repair-{stamp}"

    def _provider_spent() -> float | None:
        if not hasattr(provider, "budget_report"):
            return None
        report = provider.budget_report()
        if not isinstance(report, dict):
            return None
        spent = report.get("spent_usd")
        if (
            isinstance(spent, bool)
            or not isinstance(spent, (int, float))
            or not math.isfinite(float(spent))
        ):
            return None
        return float(spent)

    def _step_spend_delta(before: float | None) -> dict[str, float]:
        after = _provider_spent()
        if before is None or after is None:
            return {}
        return {"_durable_actual_cost_usd": round(max(0.0, after - before), 8)}

    initial_spend = _provider_spent()

    def usage_receipt() -> dict[str, Any]:
        if not hasattr(provider, "budget_report"):
            return {"cycle_spent_usd": None}
        usage = provider.budget_report()
        spent = _provider_spent()
        delta = None
        if initial_spend is not None and spent is not None and spent >= initial_spend:
            delta = round(spent - initial_spend, 10)
        return {"claude_api_usage": usage, "cycle_spent_usd": delta}

    try:
        durable_runtime.load_task(tid, state_dir=state_dir)
    except durable_runtime.DurableRuntimeError:
        durable_runtime.create_task(
            tid,
            target,
            ["select_files", "draft_and_validate_1", "finalize_or_retry"],
            assumptions=[f"provider={getattr(provider, 'provider_id', 'unknown')}"],
            max_steps=8,
            max_cost_usd=5.0,
            state_dir=state_dir,
        )

    def _step_select(_ctx: dict[str, Any]) -> dict[str, Any]:
        before_spend = _provider_spent()
        files, rationale = select_files(provider, target, model, catalog)
        if effect_target is not None and effect_target not in files:
            files = [effect_target, *files[:MAX_SELECTED_FILES - 1]]
            rationale += f" Operator required {effect_target}."
        return {"files": files, "rationale": rationale, **_step_spend_delta(before_spend)}

    def _step_attempt_1(ctx: dict[str, Any]) -> dict[str, Any]:
        before_spend = _provider_spent()
        sel = ctx["select_files"]
        snapshot, archive_sha = build_source_archive(root)
        patch = draft_patch(
            provider,
            target,
            model,
            sel["files"],
            sel["rationale"],
            root,
            **({"effect_target": effect_target} if effect_target is not None else {}),
        )
        validation = validate_on_modal(snapshot, patch["patch"], root=root)
        if validation.get("archive_sha256") != archive_sha:
            raise SelfRepairError("Modal validation result is not bound to the submitted source archive.")
        if validation.get("patch_sha256") != patch["patch_sha256"]:
            raise SelfRepairError("Modal validation result is not bound to the exact candidate patch.")
        norm = _validation_record(validation)
        return {
            "archive_sha": archive_sha,
            "patch": patch,
            "validation": validation,
            "normalized": norm,
            **_step_spend_delta(before_spend),
        }

    def _step_finalize(ctx: dict[str, Any]) -> dict[str, Any]:
        before_spend = _provider_spent()
        sel = ctx["select_files"]
        first = ctx["draft_and_validate_1"]
        attempts = [{
            "attempt": 1,
            "patch_sha256": first["patch"]["patch_sha256"],
            "validation_status": first["normalized"]["status"],
            "report_sha256": first["normalized"]["report_sha256"],
        }]
        last_patch = first["patch"]
        last_validation = first["validation"]
        normalized = first["normalized"]
        archive_sha = first["archive_sha"]

        if normalized["status"] != "passed" and max_attempts == 2:
            snapshot, archive_sha = build_source_archive(root)
            feedback = (
                "Your prior patch failed the fixed, network-blocked validation. Keep the same selected files, "
                "address these results, and return one corrected unified diff. Failure report: "
                + json.dumps(last_validation, ensure_ascii=False)[:6000]
            )
            last_patch = draft_patch(
                provider,
                target,
                model,
                sel["files"],
                sel["rationale"],
                root,
                feedback=feedback,
                **({"effect_target": effect_target} if effect_target is not None else {}),
            )
            last_validation = validate_on_modal(snapshot, last_patch["patch"], root=root)
            if last_validation.get("archive_sha256") != archive_sha:
                raise SelfRepairError("Modal validation result is not bound to the submitted source archive.")
            if last_validation.get("patch_sha256") != last_patch["patch_sha256"]:
                raise SelfRepairError("Modal validation result is not bound to the exact candidate patch.")
            normalized = _validation_record(last_validation)
            attempts.append({
                "attempt": 2,
                "patch_sha256": last_patch["patch_sha256"],
                "validation_status": normalized["status"],
                "report_sha256": normalized["report_sha256"],
            })

        if normalized["status"] == "passed":
            from . import improvement_package

            created = improvement_package.create_package(
                root,
                last_patch["patch"],
                {
                    "summary": last_patch["summary"],
                    "rationale": (last_patch["rationale"] + "\n\nFile selection: " + sel["rationale"])[:8000],
                    "evidence": [
                        f"Coding model provider: {getattr(provider, 'provider_id', 'unknown')}",
                        f"Self-model SHA-256: {hashlib.sha256(json.dumps(model, sort_keys=True, separators=(',', ':')).encode()).hexdigest()}",
                        f"Scorecard SHA-256: {model['evidence']['scorecard_sha256']}",
                        f"Modal source archive SHA-256: {archive_sha}",
                        *(f"Prior failed attempt SHA-256: {row['patch_sha256']}" for row in attempts[:-1]),
                    ],
                    "risks": [last_patch["risks"]],
                    "rollback": last_patch["rollback"],
                },
                normalized,
            )
            return {
                "status": "awaiting_owner_approval",
                "durable_task_id": tid,
                "package": created,
                "model_provider": getattr(provider, "provider_id", "unknown"),
                "summary": last_patch["summary"],
                "rationale": last_patch["rationale"],
                "risks": last_patch["risks"],
                "attempts": attempts,
                "approval_required_to_apply": True,
                **usage_receipt(),
                **_step_spend_delta(before_spend),
            }

        return {
            "status": "candidate_rejected",
            "durable_task_id": tid,
            "goal": target,
            "selected_paths": sel["files"],
            "patch_sha256": last_patch["patch_sha256"],
            "validation": normalized,
            "attempts": attempts,
            "approval_required_to_apply": False,
            "message": "The candidate failed validation; no apply-approval package was created.",
            **usage_receipt(),
            **_step_spend_delta(before_spend),
        }

    steps = [
        durable_runtime.DurableStep("select_files", _step_select, idempotency_key=f"{tid}-select", idempotent=False, max_retries=0),
        durable_runtime.DurableStep("draft_and_validate_1", _step_attempt_1, idempotency_key=f"{tid}-draft1", idempotent=False, max_retries=0),
        durable_runtime.DurableStep("finalize_or_retry", _step_finalize, idempotency_key=f"{tid}-final", idempotent=False, max_retries=0),
    ]
    final_state = durable_runtime.run_durable_plan(
        tid, steps, state_dir=state_dir, stop_after_steps=stop_after_steps
    )
    if final_state["status"] == "interrupted":
        return {
            "status": "interrupted",
            "durable_task_id": tid,
            "next_action": final_state.get("next_action"),
            **usage_receipt(),
        }
    if final_state["status"] != "completed":
        raise SelfRepairError(final_state.get("last_error") or "Durable self-repair cycle failed.")
    return final_state["context"]["finalize_or_retry"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Self-repair Solaceo Autonomous and stage a tested approval package")
    parser.add_argument("--goal", help="Optional improvement goal; defaults to the self-model's program-level gap")
    parser.add_argument("--provider", choices=["auto", "claude", "local"], default="auto",
                        help="Use configured Claude API, loopback Ollama, or auto-select with Claude preferred")
    parser.add_argument("--out", type=Path, help="Optional new JSON result file; must not already exist")
    parser.add_argument("--effect-target", help="Require an executable syntax change to this source path before Modal")
    parser.add_argument("--draft-only", action="store_true", help="Draft a patch without running candidate validation")
    args = parser.parse_args(argv)
    if args.draft_only and args.effect_target is not None:
        parser.error("--effect-target requires validation mode.")
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("--out must be a new path; refusing to overwrite.")
    try:
        provider = configured_provider(args.provider)
        proposal = (prepare(args.goal, provider=provider) if args.draft_only
                    else prepare_validated(args.goal, provider=provider, effect_target=args.effect_target))
    except (OSError, PlannerError, SelfRepairError, ValueError) as exc:
        parser.error(str(exc))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(proposal, indent=2, sort_keys=True) + "\n")
    print(json.dumps(proposal, indent=2, sort_keys=True))
    return 0 if proposal["status"] == "awaiting_owner_approval" else 3


if __name__ == "__main__":
    raise SystemExit(main())

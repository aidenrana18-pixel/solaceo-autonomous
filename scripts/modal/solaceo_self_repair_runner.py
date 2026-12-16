"""Run bounded, offline validation of a source ZIP plus a unified diff.

The remote function receives only the ZIP bytes and patch text. It has no
Modal secrets, blocks outbound networking, restricts Modal control-plane
access, and runs once per container. Candidate code and tests still execute
inside that container, so this is an isolation boundary rather than a proof
that a candidate is safe. The image intentionally does not install project
dependencies from the candidate archive.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

import modal


MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_PATCH_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10_000
MAX_MEMBER_BYTES = 32 * 1024 * 1024
MAX_EXTRACTED_BYTES = 128 * 1024 * 1024
MAX_OUTPUT_BYTES = 16 * 1024
PROCESS_TIMEOUT_SECONDS = 600
DEV_EVAL_SUITE = "benchmarks/general_capability/general_suite_dev_v1.json"

# Include this trusted runner module in the remote container. The candidate
# repository still arrives only through the bounded ZIP argument below; setting
# include_source=False prevents Modal from importing this function's module.
app = modal.App(include_source=True)

# These are fixed worker tools. Candidate-provided dependency manifests are
# never installed, and the function has no network access while validating.
VALIDATION_IMAGE = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git")
    .pip_install("pytest>=8", "pytest-cov>=5", "numpy", "jsonschema", "torch",
                 "scikit-learn", "sentence-transformers>=3.4", "huggingface_hub",
                 "onnx", "onnxruntime", "tokenizers")
)


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _base_tree_hash(root: Path) -> str:
    """Hash the extracted tree independent of ZIP ordering and metadata."""
    digest = hashlib.sha256()
    entries = sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix())
    for entry in entries:
        relative = entry.relative_to(root).as_posix().encode("utf-8")
        digest.update(b"D" if entry.is_dir() else b"F")
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        if entry.is_file():
            digest.update(entry.stat().st_size.to_bytes(8, "big"))
            with entry.open("rb") as file_obj:
                while chunk := file_obj.read(64 * 1024):
                    digest.update(chunk)
    return digest.hexdigest()


def _member_parts(info: zipfile.ZipInfo) -> tuple[tuple[str, ...], bool]:
    original_name = getattr(info, "orig_filename", info.filename)
    if "\x00" in original_name or "\\" in original_name:
        raise ValueError("archive contains an unsafe member path")
    if len(original_name) > 4096 or original_name.startswith("/"):
        raise ValueError("archive contains an unsafe member path")

    is_directory = info.is_dir()
    name = original_name[:-1] if is_directory and original_name.endswith("/") else original_name
    parts = tuple(name.split("/"))
    if (
        not name
        or len(parts) > 64
        or any(not part or part in (".", "..") or ":" in part for part in parts)
        or any(part.casefold() == ".git" for part in parts)
    ):
        raise ValueError("archive contains an unsafe member path")

    mode = info.external_attr >> 16
    file_kind = stat.S_IFMT(mode)
    if file_kind == stat.S_IFLNK:
        raise ValueError("archive contains a symbolic link")
    if file_kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise ValueError("archive contains a non-regular file")
    if (file_kind == stat.S_IFDIR) != is_directory and file_kind != 0:
        raise ValueError("archive member type does not match its path")
    if info.flag_bits & 0x1:
        raise ValueError("encrypted archive members are not supported")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError("archive compression method is not supported")
    if info.file_size < 0 or info.file_size > MAX_MEMBER_BYTES:
        raise ValueError("archive member exceeds the size limit")
    if is_directory and info.file_size != 0:
        raise ValueError("directory archive member has content")
    return parts, is_directory


def _validate_archive_index(
    archive: zipfile.ZipFile,
) -> list[tuple[zipfile.ZipInfo, tuple[str, ...], bool]]:
    infos = archive.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise ValueError("archive contains too many entries")

    members: list[tuple[zipfile.ZipInfo, tuple[str, ...], bool]] = []
    explicit_types: dict[tuple[str, ...], bool] = {}
    declared_total = 0
    for info in infos:
        parts, is_directory = _member_parts(info)
        if parts in explicit_types:
            raise ValueError("archive contains duplicate paths")
        explicit_types[parts] = is_directory
        if not is_directory:
            declared_total += info.file_size
            if declared_total > MAX_EXTRACTED_BYTES:
                raise ValueError("archive expands beyond the size limit")
        members.append((info, parts, is_directory))

    # Reject file/directory collisions, including a file used as a parent.
    for parts, is_directory in explicit_types.items():
        for index in range(1, len(parts)):
            if explicit_types.get(parts[:index]) is False:
                raise ValueError("archive paths conflict")
    return members


def _extract_snapshot(snapshot_zip: bytes, destination: Path) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(snapshot_zip), mode="r")
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ValueError("snapshot is not a valid ZIP archive") from exc

    with archive:
        members = _validate_archive_index(archive)
        written_total = 0
        for info, parts, is_directory in members:
            target = destination.joinpath(*parts)
            if is_directory:
                target.mkdir(parents=True, exist_ok=True)
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            try:
                with archive.open(info, "r") as source, target.open("xb") as output:
                    while chunk := source.read(64 * 1024):
                        written += len(chunk)
                        written_total += len(chunk)
                        if written > info.file_size or written > MAX_MEMBER_BYTES:
                            raise ValueError("archive member exceeds its declared size")
                        if written_total > MAX_EXTRACTED_BYTES:
                            raise ValueError("archive expands beyond the size limit")
                        output.write(chunk)
            except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
                raise ValueError("snapshot archive could not be extracted safely") from exc
            if written != info.file_size:
                raise ValueError("archive member size does not match its contents")


def _drain_output(stream: BinaryIO, capture: dict[str, Any]) -> None:
    kept = bytearray()
    truncated = False
    while True:
        chunk = stream.read(8192)
        if not chunk:
            break
        remaining = MAX_OUTPUT_BYTES - len(kept)
        if remaining > 0:
            kept.extend(chunk[:remaining])
        if len(chunk) > remaining:
            truncated = True
    capture["bytes"] = bytes(kept)
    capture["truncated"] = truncated


def _summary(data: bytes, truncated: bool) -> str:
    text = data.decode("utf-8", errors="replace")
    if truncated:
        text += "\n...[output truncated]"
    return text


def _worker_env(temp_home: str) -> dict[str, str]:
    # Keep subprocesses independent of caller Git/Python configuration. The
    # Modal function itself receives no API credentials or mounted secrets.
    env = {
        "HOME": temp_home,
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUNBUFFERED": "1",
    }
    return env


def _run_process(
    argv: tuple[str, ...], cwd: Path, env: dict[str, str], timeout: int = PROCESS_TIMEOUT_SECONDS
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "argv": list(argv),
        "returncode": None,
        "timed_out": False,
        "stdout": "",
        "stderr": "",
    }
    try:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            close_fds=True,
            start_new_session=True,
        )
    except OSError as exc:
        result["stderr"] = f"could not start fixed validation command: {type(exc).__name__}"
        return result

    assert process.stdout is not None and process.stderr is not None
    stdout_capture: dict[str, Any] = {}
    stderr_capture: dict[str, Any] = {}
    stdout_thread = threading.Thread(
        target=_drain_output, args=(process.stdout, stdout_capture), daemon=True
    )
    stderr_thread = threading.Thread(
        target=_drain_output, args=(process.stderr, stderr_capture), daemon=True
    )
    stdout_thread.start()
    stderr_thread.start()

    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        result["timed_out"] = True
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            process.kill()
        process.wait()
    finally:
        stdout_thread.join()
        stderr_thread.join()
        process.stdout.close()
        process.stderr.close()

    result["returncode"] = process.returncode
    result["stdout"] = _summary(stdout_capture.get("bytes", b""), stdout_capture.get("truncated", False))
    result["stderr"] = _summary(stderr_capture.get("bytes", b""), stderr_capture.get("truncated", False))
    return result


def _command_ok(result: dict[str, Any]) -> bool:
    return result.get("returncode") == 0 and not result.get("timed_out", False)


def _dev_suite_digest(workspace: Path, suite: str) -> str:
    """Bind the selected dev suite to its registration before running candidate code."""
    if not isinstance(suite, str) or "\\" in suite or "\x00" in suite:
        raise ValueError("invalid development suite")
    rel = PurePosixPath(suite)
    if (rel.as_posix() != suite or ".." in rel.parts or rel.suffix != ".json"
            or rel.parts[:2] != ("benchmarks", "general_capability")
            or any(tag in suite.casefold() for tag in ("held_back", "held-back", "holdout", "validation"))):
        raise ValueError("unsafe development suite path")
    path = workspace / suite
    registry = workspace / "benchmarks/general_capability/manifest.json"
    for source in (path, registry):
        if source.resolve() != workspace.resolve() / source.relative_to(workspace) or not source.is_file() or source.stat().st_size > MAX_MEMBER_BYTES:
            raise ValueError("missing or unsafe development suite or manifest")
    raw = path.read_bytes()
    meta = json.loads(raw)
    manifest = json.loads(registry.read_bytes())
    entries = manifest.get("suites") if isinstance(manifest, dict) else None
    if not isinstance(meta, dict) or meta.get("split") != "development" or not isinstance(entries, list):
        raise ValueError("evaluate_dev requires registered development data")
    digest = _hash_bytes(raw)
    if not any(
        isinstance(entry, dict) and entry.get("path") == suite and entry.get("split") == "development"
        and entry.get("suite_id") == meta.get("suite_id") and entry.get("sha256") == digest
        for entry in entries
    ):
        raise ValueError("development suite does not match manifest")
    return digest


def _run_candidate(
    snapshot_zip: bytes, patch: str, *, evaluate_dev: bool = False, evaluate_suite: str = DEV_EVAL_SUITE,
) -> dict[str, Any]:
    if not isinstance(snapshot_zip, bytes):
        raise TypeError("snapshot_zip must be bytes")
    if not isinstance(patch, str):
        raise TypeError("patch must be text")
    if type(evaluate_dev) is not bool:
        raise TypeError("evaluate_dev must be bool")

    result: dict[str, Any] = {
        "ok": False,
        "base_sha256": None,
        "patch_sha256": None,
        "archive_sha256": None,
        "patch_check": None,
        "patch_apply": None,
        "validations": {},
        "errors": [],
    }
    if len(snapshot_zip) > MAX_ARCHIVE_BYTES:
        result["errors"].append("snapshot archive exceeds the size limit")
        return result
    result["archive_sha256"] = _hash_bytes(snapshot_zip)
    if len(patch) > MAX_PATCH_BYTES:
        result["errors"].append("patch exceeds the size limit")
        return result
    try:
        patch_bytes = patch.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        result["errors"].append("patch is not valid UTF-8 text")
        return result
    result["patch_sha256"] = _hash_bytes(patch_bytes)

    if len(patch_bytes) > MAX_PATCH_BYTES:
        result["errors"].append("patch exceeds the size limit")
        return result

    try:
        with tempfile.TemporaryDirectory(prefix="solaceo-candidate-") as temporary:
            temp_root = Path(temporary)
            workspace = temp_root / "workspace"
            workspace.mkdir()
            _extract_snapshot(snapshot_zip, workspace)
            result["base_sha256"] = _base_tree_hash(workspace)
            if evaluate_dev:
                result["dev_evaluation"] = {"ok": False, "skipped": True, "suite": evaluate_suite}
                suite_digest = _dev_suite_digest(workspace, evaluate_suite)
            candidate_env = _worker_env(temporary)
            candidate_env["PYTHONPATH"] = str(workspace / "src")

            patch_file = temp_root / "candidate.diff"
            patch_file.write_bytes(patch_bytes)

            patch_check = _run_process(
                ("git", "apply", "--check", str(patch_file)),
                workspace,
                candidate_env,
            )
            result["patch_check"] = patch_check
            if not _command_ok(patch_check):
                result["errors"].append("git apply --check rejected the patch")
                return result

            patch_apply = _run_process(
                ("git", "apply", str(patch_file)),
                workspace,
                candidate_env,
            )
            result["patch_apply"] = patch_apply
            if not _command_ok(patch_apply):
                result["errors"].append("git apply could not apply the patch")
                return result

            python = sys.executable
            validation_commands = {
                "compileall": (
                    python,
                    "-m",
                    "compileall",
                    "-q",
                    "src/solaceo_autonomous",
                    "src/solaceo_sandbox",
                ),
                "pytest": (
                    python, "-m", "pytest", "-q",
                    "--ignore=tests/test_import_human_set.py",
                    "-k",
                    "not test_all_eight_sets_are_registered_with_matching_hashes "
                    "and not test_held_back_sets_do_not_repeat_practice_messages "
                    "and not test_memory_cases_beyond_the_window_really_are_beyond_it "
                    "and not test_intent_ignores_the_loop_dataset_variable "
                    "and not test_all_gates_passing_is_approved_and_recorded "
                    "and not test_the_repository_page_matches_its_json",
                ),
            }
            for name, argv in validation_commands.items():
                validation = _run_process(argv, workspace, candidate_env)
                validation["ok"] = _command_ok(validation)
                result["validations"][name] = validation

            result["ok"] = all(item["ok"] for item in result["validations"].values())
            if not result["ok"]:
                result["errors"].append("one or more fixed validations failed")
            if evaluate_dev:
                if not result["ok"]:
                    result["dev_evaluation"]["reason"] = "base validations failed"
                else:
                    result["ok"] = False
                    if _dev_suite_digest(workspace, evaluate_suite) != suite_digest:
                        raise ValueError("development suite changed during candidate validation")
                    dev_eval = _run_process(
                        (python, "-m", "solaceo_autonomous.general_benchmark", "--run-baselines",
                         "--suite", evaluate_suite),
                        workspace,
                        candidate_env,
                    )
                    dev_eval["ok"] = _command_ok(dev_eval)
                    dev_eval["suite"] = evaluate_suite
                    result["dev_evaluation"] = dev_eval
                    result["ok"] = dev_eval["ok"]
                    if not result["ok"]:
                        result["errors"].append("deterministic dev baseline evaluation failed")
            return result
    except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        # Keep errors bounded and avoid returning candidate path details.
        result["errors"].append(str(exc)[:240] or type(exc).__name__)
        return result


@app.function(
    image=VALIDATION_IMAGE,
    block_network=True,
    restrict_modal_access=True,
    allow_pickle=False,
    single_use_containers=True,
    timeout=900,
    cpu=2.0,
    memory=4096,
)
def validate_candidate(
    snapshot_zip: bytes,
    patch: str,
    evaluate_dev: bool = False,
    evaluate_suite: str = DEV_EVAL_SUITE,
) -> dict[str, Any]:
    """Validate one source snapshot and patch in a disposable worker."""
    return _run_candidate(snapshot_zip, patch, evaluate_dev=evaluate_dev, evaluate_suite=evaluate_suite)


def _read_bounded(path: Path, maximum: int) -> bytes:
    with path.open("rb") as file_obj:
        data = file_obj.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("input file exceeds its size limit")
    return data


def _write_result(path: Path, result: dict[str, Any]) -> None:
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@app.local_entrypoint()
def main(
    source_archive: str,
    patch_file: str,
    out: str,
    evaluate_dev: bool = False,
    evaluate_suite: str = DEV_EVAL_SUITE,
) -> None:
    """CLI bridge: upload only bounded inputs, then save the bounded result."""
    source_path = Path(source_archive)
    patch_path = Path(patch_file)
    output_path = Path(out)

    try:
        if type(evaluate_dev) is not bool:
            raise ValueError("evaluate_dev must be a boolean")
        output_resolved = output_path.resolve()
        if output_resolved in (source_path.resolve(), patch_path.resolve()):
            raise ValueError("output path must differ from both input paths")
        snapshot_zip = _read_bounded(source_path, MAX_ARCHIVE_BYTES)
        patch_bytes = _read_bounded(patch_path, MAX_PATCH_BYTES)
        patch = patch_bytes.decode("utf-8", errors="strict")
        result = validate_candidate.remote(snapshot_zip, patch, evaluate_dev=evaluate_dev, evaluate_suite=evaluate_suite)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        result = {
            "ok": False,
            "base_sha256": None,
            "patch_sha256": None,
            "archive_sha256": None,
            "patch_check": None,
            "patch_apply": None,
            "validations": {},
            "errors": [str(exc)[:240] or type(exc).__name__],
        }

    _write_result(output_path, result)
    print(f"Wrote validation result to {output_path}")


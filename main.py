#!/usr/bin/env python3
"""AI-StickyPad — launcher, installer, GitHub updater and packager.

Run:  python main.py

Menu:
  1  Run app (direct)                   [default]
  2  Install everything (full setup)
  3  Update from GitHub (hash-check, changed files only)
  4  Build installer     -> output/
  5  Build portable EXE  -> output/
  0  Exit

Direct run does NOT check libraries every time — it just starts Electron.
Option 2 installs every dependency once; option 3 fetches the latest GitHub
tree, compares file hashes with the local copy and rewrites ONLY the files
that actually changed (each download is hash-verified before writing).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

# VS Code / some terminals set this; Electron then boots as Node and dies.
os.environ.pop("ELECTRON_RUN_AS_NODE", None)

NPM = shutil.which("npm") or shutil.which("npm.cmd")
NPX = shutil.which("npx") or shutil.which("npx.cmd")
ELECTRON_EXE = ROOT / "node_modules" / "electron" / "dist" / "electron.exe"
ENGINE_SCRIPT = ROOT / "stt" / "engine.py"
SETUP_SCRIPT = ROOT / "stt" / "setup.py"
OUTPUT_DIR = ROOT / "output"
STATE_FILE = ROOT / ".update-state.json"
FALLBACK_REMOTE = "https://github.com/RishuBurnwal/AI-StickyPad.git"

PY_PACKAGES = [
    ("numpy", "numpy"),
    ("faster-whisper", "faster_whisper"),
    ("silero-vad", "silero_vad"),
    ("sounddevice", "sounddevice"),
    ("soundcard", "soundcard"),
]
DEFAULT_MODEL = "small"

MENU = """
========================================
  AI-StickyPad
========================================
  1  Run app (direct)                     [default]
  2  Install everything (full setup)
  3  Update from GitHub (hash-verified)
  4  Build installer     -> output/
  5  Build portable EXE  -> output/
  0  Exit
========================================
  Press Enter = run the app directly
"""


def pause(msg: str = "Press Enter to continue...") -> None:
    try:
        input(msg)
    except EOFError:
        pass


def step(msg: str) -> None:
    print(f"\n=== {msg} ===", flush=True)


def run(cmd: list[str], **kwargs) -> int:
    print("\n>", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=str(ROOT), **kwargs)
    return r.returncode


def _child_env() -> dict[str, str]:
    skip = {"ELECTRON_RUN_AS_NODE", "ELECTRON_NO_ASAR"}
    env = {k: v for k, v in os.environ.items() if k not in skip}
    env.pop("ELECTRON_RUN_AS_NODE", None)
    return env


# ---------------------------------------------------------------------------
# 1) Direct run — no dependency checks, just launch
# ---------------------------------------------------------------------------

def option_run() -> None:
    if not ELECTRON_EXE.is_file():
        print(f"Electron is not installed yet:\n  {ELECTRON_EXE}")
        print("Run option 2 (Install everything) once, then try again.")
        return
    print("Starting AI-StickyPad...")
    os.environ.pop("ELECTRON_RUN_AS_NODE", None)
    log_path = ROOT / "electron-launch.log"
    creation = 0
    if sys.platform == "win32":
        creation = 0x01000000 | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        log_f = log_path.open("w", encoding="utf-8")
    except OSError:
        log_f = subprocess.DEVNULL
    try:
        proc = subprocess.Popen(
            [str(ELECTRON_EXE), str(ROOT)],
            cwd=str(ROOT),
            env=_child_env(),
            stdout=log_f,
            stderr=subprocess.STDOUT,
            creationflags=creation,
        )
    except OSError as err:
        print("ERROR: could not start Electron:", err)
        return
    finally:
        if log_f is not subprocess.DEVNULL:
            try:
                log_f.close()
            except OSError:
                pass
    time.sleep(1.2)
    code = proc.poll()
    if code is None:
        print("App launched (control bar is in the top-right).")
        print("If you already had a copy running, that instance was reused.")
        return
    print(f"Electron exited immediately (code {code}).")
    try:
        tail = log_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        tail = ""
    if tail:
        print("--- electron-launch.log ---")
        print(tail[-2000:])
    else:
        print("No log output. Is another copy already running, or is the binary blocked?")


# ---------------------------------------------------------------------------
# 2) Full installation — every dependency, models, engine check
# ---------------------------------------------------------------------------

def ensure_node() -> bool:
    if not NPM:
        print("ERROR: npm was not found. Install Node.js: https://nodejs.org/")
        return False
    node = shutil.which("node") or shutil.which("node.exe")
    if not node:
        print("ERROR: node was not found. Node.js must be on PATH.")
        return False
    return True


def _pythons() -> list[str]:
    out = [sys.executable]
    py = shutil.which("py")
    if py:
        for ver in ("3.14", "3.13", "3.12", "3.11"):
            out.append(f"{py} -{ver}")
    return out


def _py_run(python_cmd: str, args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(python_cmd.split() + args, cwd=str(ROOT),
                          capture_output=True, text=True, timeout=timeout)


def _has_pip(python_cmd: str) -> bool:
    try:
        return _py_run(python_cmd, ["-m", "pip", "--version"], timeout=60).returncode == 0
    except Exception:
        return False


def _import_missing(python_cmd: str) -> list[tuple[str, str]]:
    missing = []
    for pip_name, module in PY_PACKAGES:
        try:
            r = _py_run(python_cmd, ["-c", f"import {module}"], timeout=90)
            if r.returncode != 0:
                missing.append((pip_name, module))
        except Exception:
            missing.append((pip_name, module))
    return missing


def _engine_ok(python_cmd: str) -> bool:
    try:
        return _py_run(python_cmd, [str(ENGINE_SCRIPT), "--check-runtime"], timeout=90).returncode == 0
    except Exception:
        return False


def _model_ok() -> bool:
    models = ROOT / "stt" / "models"
    if not models.is_dir():
        return False
    if not any(models.glob(f"models--Systran--faster-whisper-{DEFAULT_MODEL}*")):
        return False
    return (models / "silero_vad.onnx").is_file()


def option_install() -> None:
    step("FULL INSTALLATION - all libraries, speech models and runtime")
    ok = True

    # --- Node.js + npm packages (electron, playwright, builder) ---
    if ensure_node():
        print("\nInstalling npm packages...")
        if run([NPM, "install", "--no-audit", "--no-fund"]) == 0 and ELECTRON_EXE.is_file():
            print("  npm packages: OK")
        else:
            print("  npm packages: FAILED")
            ok = False
    else:
        ok = False

    # --- Python speech-engine packages ---
    chosen = None
    candidates = [c for c in _pythons() if _has_pip(c)]
    if not candidates:
        print("ERROR: no Python interpreter with pip found.")
        ok = False
    for cand in candidates:
        missing = _import_missing(cand)
        if missing:
            names = [m[0] for m in missing]
            print(f"\nInstalling Python packages for {cand}: {', '.join(names)}")
            cmd = cand.split() + ["-m", "pip", "install", "--prefer-binary", "--user"] + names
            code = run(cmd)
            if code != 0:
                code = run(cand.split() + ["-m", "pip", "install", "--prefer-binary"] + names)
            missing = _import_missing(cand)
        if not missing:
            chosen = cand
            print(f"  Python engine packages: OK ({cand})")
            break
        print(f"  Still missing for {cand}: {', '.join(m[1] for m in missing)}")
    if not chosen:
        print("ERROR: could not install all Python engine packages.")
        ok = False

    # --- Speech model + Silero VAD ---
    if chosen:
        if _model_ok():
            print(f"\n  Speech model ({DEFAULT_MODEL}) + Silero VAD: already installed")
        else:
            print(f"\nDownloading speech model ({DEFAULT_MODEL}) + Silero VAD...")
            code = run(chosen.split() + [str(SETUP_SCRIPT), "--model", DEFAULT_MODEL])
            if code == 0 and _model_ok():
                print("  Speech model: OK")
            else:
                print("  Speech model: FAILED")
                ok = False
        # --- Engine self-check ---
        if ok and _engine_ok(chosen):
            print("  Engine runtime check: OK")
        elif ok:
            print("  Engine runtime check: FAILED")
            ok = False

    print("\nINSTALLATION: " + ("COMPLETE - everything is ready." if ok
                                else "INCOMPLETE - see errors above."))


# ---------------------------------------------------------------------------
# 3) Update from GitHub — hash compare, only changed files are overwritten
# ---------------------------------------------------------------------------

def _git(*args: str) -> str | None:
    git = shutil.which("git")
    if not git:
        return None
    try:
        r = subprocess.run([git, *args], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def _repo_info() -> tuple[str, str, str]:
    url = _git("remote", "get-url", "origin") or FALLBACK_REMOTE
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url.strip())
    if not m:
        raise RuntimeError(f"Cannot parse a GitHub repo from remote: {url}")
    owner, repo = m.group(1), m.group(2)
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if not branch or branch == "HEAD":
        branch = "main"
    return owner, repo, branch


def _http_get(url: str, binary: bool = False) -> bytes | str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "AI-StickyPad-Updater",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    return data if binary else data.decode("utf-8")


def _blob_sha(data: bytes) -> str:
    """Git blob SHA-1: the exact hash GitHub reports for every file."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _local_blob_sha(path: Path) -> str:
    """Hash a local file the way git stores it (CRLF -> LF for text files),
    so a Windows check-out with autocrlf does not look modified."""
    data = path.read_bytes()
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    return _blob_sha(data)


def _read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(commit: str) -> None:
    try:
        STATE_FILE.write_text(json.dumps(
            {"commit": commit, "syncedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=2
        ), encoding="utf-8")
    except OSError:
        pass


def option_update() -> None:
    step("UPDATE FROM GITHUB - hash verify, changed files only")
    try:
        owner, repo, branch = _repo_info()
        api = f"https://api.github.com/repos/{owner}/{repo}"
        ref = json.loads(_http_get(f"{api}/git/refs/heads/{urllib.parse.quote(branch)}"))
        commit = (ref.get("object") or {}).get("sha")
        if not commit:
            raise RuntimeError("GitHub did not return the branch commit hash.")
        tree = json.loads(_http_get(f"{api}/git/trees/{commit}?recursive=1"))
        blobs = [e for e in tree.get("tree", []) if e.get("type") == "blob"]
        if not blobs:
            raise RuntimeError("GitHub returned an empty file tree.")
        if tree.get("truncated"):
            print("WARNING: GitHub tree was truncated; very large repos may miss files.")
    except Exception as err:
        print("Update failed:", err)
        return

    state = _read_state()
    local_commit = _git("rev-parse", "HEAD") or state.get("commit") or "unknown"
    print(f"Repository : {owner}/{repo} ({branch})")
    print(f"GitHub hash: {commit}")
    print(f"Local hash : {local_commit}")

    # Compare every remote file's git blob hash with the local file.
    changed: list[tuple[dict, Path]] = []
    for e in blobs:
        rel = e.get("path", "")
        parts = Path(rel).parts
        if not rel or rel.startswith(".git/") or ".." in parts or Path(rel).is_absolute():
            continue
        target = ROOT / Path(rel)
        try:
            local_sha = _local_blob_sha(target)
        except OSError:
            local_sha = None
        if local_sha != e.get("sha"):
            changed.append((e, target))

    if not changed:
        print("Already up to date — every remote file matches its local hash.")
        _write_state(commit)
        return

    print(f"\n{len(changed)} changed/added file(s) detected:")
    for e, _target in changed:
        print("  -", e["path"])

    updated = 0
    failed = 0
    for e, target in changed:
        rel = e["path"]
        url = (f"https://raw.githubusercontent.com/{owner}/{repo}/{commit}/"
               + urllib.parse.quote(rel))
        try:
            data = _http_get(url, binary=True)
            if _blob_sha(data) != e.get("sha"):
                print(f"  [HASH MISMATCH] {rel} — skipped")
                failed += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".update-tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
            print(f"  updated {rel}  ({e['sha'][:10]})")
            updated += 1
        except Exception as err:
            print(f"  [FAILED] {rel}: {err}")
            failed += 1

    _write_state(commit)
    print(f"\nUPDATE: {updated} file(s) updated, {failed} failed. "
          "All other files were left untouched.")


# ---------------------------------------------------------------------------
# 4 & 5) Build installer / portable EXE into output/
# ---------------------------------------------------------------------------

def ensure_deps() -> bool:
    if not ensure_node():
        return False
    if not ELECTRON_EXE.is_file():
        print("Electron is missing — run option 2 (Install everything) first.")
        return False
    return True


def _build(target: str) -> None:
    if not ensure_deps():
        return
    if not NPX:
        print("ERROR: npx was not found.")
        return
    OUTPUT_DIR.mkdir(exist_ok=True)
    print(f"Building {target} (electron-builder --win {target} --x64) ...")
    print(f"Output folder: {OUTPUT_DIR}")
    print("The first run may take a while (Electron download).")
    code = run([
        NPX, "--yes", "electron-builder",
        "--win", target, "--x64",
        "--config.directories.output=output",
    ])
    if code == 0:
        print(f"\nDone. Files in {OUTPUT_DIR}:")
        if OUTPUT_DIR.is_dir():
            for p in sorted(OUTPUT_DIR.rglob("*")):
                if p.is_file() and p.suffix.lower() in {".exe", ".zip", ".yml"}:
                    print(" ", p.relative_to(ROOT))
    else:
        print(f"{target} build failed. See the error above.")


def option_installer() -> None:
    _build("nsis")


def option_portable() -> None:
    _build("portable")


# ---------------------------------------------------------------------------
# Menu loop
# ---------------------------------------------------------------------------

def main() -> None:
    while True:
        print(MENU)
        try:
            choice = input("Option (0-5, Enter = run direct): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            return
        if choice in ("", "1"):
            option_run()
            pause()
        elif choice == "2":
            option_install()
            pause()
        elif choice == "3":
            option_update()
            pause()
        elif choice == "4":
            option_installer()
            pause()
        elif choice == "5":
            option_portable()
            pause()
        elif choice == "0":
            print("Bye.")
            return
        else:
            print("Invalid option. Enter 0-5 or just press Enter to run directly.")


if __name__ == "__main__":
    main()

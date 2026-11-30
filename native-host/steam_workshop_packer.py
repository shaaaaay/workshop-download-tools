#!/usr/bin/env python3
"""Native Messaging host for packing local Steam Workshop items into ZIP or 7Z archives."""

from __future__ import annotations

import http.server
import importlib.util
import json
import os
import re
import secrets
import shutil
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

HOST_VERSION = "1.0.0"
MAX_MESSAGE_SIZE = 16 * 1024 * 1024  # 16 MiB safety cap for incoming JSON
CHUNK_SIZE = 1024 * 1024  # 1 MiB streaming chunk

DEFAULT_STEAM_ROOTS = [
    "~/.local/share/Steam",
    "~/.steam/steam",
    "~/.steam/root",
    "~/.var/app/com.valvesoftware.Steam/.local/share/Steam",
    "~/snap/steam/common/.local/share/Steam",
]

WINDOWS_FALLBACK_STEAM_ROOTS = [
    r"C:\Program Files (x86)\Steam",
    r"C:\Program Files\Steam",
    r"D:\Steam",
    r"D:\SteamLibrary",
    r"E:\Steam",
    r"E:\SteamLibrary",
]

_PATH_LINE_RE = re.compile(r'^\s*"path"\s+"((?:\\.|[^"\\])*)"\s*$')
_DIGITS_RE = re.compile(r"^\d+$")
_INVALID_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def read_native_message(stdin: Any = None) -> dict[str, Any] | None:
    """Read a single length-prefixed JSON message from stdin. Returns None on EOF."""
    stream = stdin if stdin is not None else sys.stdin.buffer
    raw_len = stream.read(4)
    if not raw_len:
        return None
    if len(raw_len) < 4:
        raise EOFError("Truncated native message length header")
    (msg_len,) = struct.unpack("<I", raw_len)
    if msg_len > MAX_MESSAGE_SIZE:
        raise ValueError(f"Message too large: {msg_len} bytes")
    payload = stream.read(msg_len)
    if len(payload) < msg_len:
        raise EOFError("Truncated native message payload")
    return json.loads(payload.decode("utf-8"))


def write_native_message(message: dict[str, Any], stdout: Any = None) -> None:
    """Write a single length-prefixed JSON message to stdout."""
    stream = stdout if stdout is not None else sys.stdout.buffer
    encoded = json.dumps(message, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("<I", len(encoded)))
    stream.write(encoded)
    stream.flush()


def parse_libraryfolders_vdf(vdf_path: Path) -> list[Path]:
    """Extract Steam library paths from a libraryfolders.vdf file."""
    libraries: list[Path] = []
    if not vdf_path.is_file():
        return libraries
    try:
        content = vdf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return libraries

    for line in content.splitlines():
        match = _PATH_LINE_RE.match(line)
        if not match:
            continue
        raw_path = match.group(1).replace("\\\\", "\\").replace('\\"', '"')
        candidate = Path(os.path.expanduser(raw_path))
        if candidate.is_dir():
            libraries.append(candidate)
    return libraries


def _discover_windows_steam_roots() -> list[Path]:
    """Discover Steam installation paths from Windows Registry and common locations."""
    roots: list[Path] = []
    if sys.platform != "win32":
        return roots

    try:
        import winreg  # type: ignore[import-not-found]

        registry_targets = [
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ]
        for hive, subkey, value_name in registry_targets:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, value_name)
                    if isinstance(val, str) and val.strip():
                        roots.append(Path(val.strip()))
            except OSError:
                continue
    except ImportError:
        pass

    for raw in WINDOWS_FALLBACK_STEAM_ROOTS:
        roots.append(Path(raw))

    return roots


def discover_steam_libraries(custom_paths: list[str] | None = None) -> list[Path]:
    """Discover deduplicated Steam library root directories on Linux and Windows."""
    seen: set[str] = set()
    libraries: list[Path] = []

    def add_lib(path: Path) -> None:
        if not path.is_dir():
            return
        real = os.path.realpath(path)
        if real not in seen:
            seen.add(real)
            libraries.append(Path(real))

    candidate_roots: list[Path] = [Path(os.path.expanduser(r)) for r in DEFAULT_STEAM_ROOTS]
    if sys.platform == "win32":
        candidate_roots.extend(_discover_windows_steam_roots())

    for root in candidate_roots:
        if not root.is_dir():
            continue
        if (root / "steamapps").is_dir():
            add_lib(root)
        for vdf_rel in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
            for lib in parse_libraryfolders_vdf(root / vdf_rel):
                add_lib(lib)

    for raw in custom_paths or []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        p = Path(os.path.expanduser(raw.strip()))
        add_lib(p)

    return libraries


def _iter_workshop_candidates(
    workshop_id: str,
    app_id: str | None,
    custom_paths: list[str] | None = None,
) -> list[tuple[Path, str]]:
    """Yield candidate (item_dir, resolved_app_id) pairs in priority order."""
    candidates: list[tuple[Path, str]] = []
    seen_dirs: set[str] = set()

    def push(item_dir: Path, resolved_app: str) -> None:
        if not item_dir.is_dir():
            return
        real = os.path.realpath(item_dir)
        if real not in seen_dirs:
            seen_dirs.add(real)
            candidates.append((Path(real), resolved_app))

    libraries = discover_steam_libraries(custom_paths)

    # Build content base roots from libraries and custom paths.
    content_bases: list[Path] = []
    for lib in libraries:
        content_bases.append(lib / "steamapps" / "workshop" / "content")
        # Also allow custom_paths that point directly to steamapps or workshop/content or workshop parent
        content_bases.append(lib / "workshop" / "content")
        content_bases.append(lib)

    if app_id:
        for base in content_bases:
            push(base / app_id / workshop_id, app_id)

    for base in content_bases:
        if not base.is_dir():
            continue
        try:
            for entry in sorted(base.iterdir()):
                if entry.is_dir() and _DIGITS_RE.match(entry.name):
                    push(entry / workshop_id, entry.name)
        except OSError:
            continue

    return candidates


def _measure_dir(directory: Path) -> tuple[int, int]:
    """Return (file_count, total_size_bytes) for a directory tree."""
    file_count = 0
    total_size = 0
    for root, _, files in os.walk(directory):
        for fname in files:
            fpath = Path(root) / fname
            try:
                total_size += fpath.stat().st_size
                file_count += 1
            except OSError:
                continue
    return file_count, total_size


def find_workshop_item(
    workshop_id: str,
    app_id: str | None = None,
    custom_paths: list[str] | None = None,
) -> dict[str, Any] | None:
    """Locate a local Steam Workshop item directory and return metadata, or None."""
    if not _DIGITS_RE.match(workshop_id or ""):
        raise ValueError("Invalid workshopId: must be digits only")
    if app_id is not None and app_id != "" and not _DIGITS_RE.match(app_id):
        raise ValueError("Invalid appId: must be digits only")

    clean_app_id = app_id if app_id else None
    candidates = _iter_workshop_candidates(workshop_id, clean_app_id, custom_paths)
    if not candidates:
        return None

    item_dir, resolved_app_id = candidates[0]
    file_count, total_size = _measure_dir(item_dir)
    return {
        "sourcePath": str(item_dir),
        "appId": resolved_app_id,
        "fileCount": file_count,
        "totalSize": total_size,
    }


def detect_7z_backend() -> tuple[str | None, str | None]:
    """Detect available 7z backend: ('cli', path), ('py7zr', 'py7zr'), or (None, None)."""
    for cmd in ("7z", "7zz", "7za"):
        found = shutil.which(cmd)
        if found:
            return ("cli", found)

    if sys.platform == "win32":
        win_candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "7-Zip" / "7z.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "7-Zip" / "7z.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "7-Zip" / "7z.exe",
        ]
        for cand in win_candidates:
            if cand.is_file():
                return ("cli", str(cand))

    if importlib.util.find_spec("py7zr") is not None:
        return ("py7zr", "py7zr")
    return (None, None)


def sanitize_filename(title: str | None, workshop_id: str, ext: str) -> str:
    """Build a safe archive filename from item title, workshop ID, and extension."""
    cleaned = _INVALID_FILENAME_CHARS_RE.sub("", (title or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    if len(cleaned) > 100:
        cleaned = cleaned[:100].rstrip(". ")
    if cleaned:
        return f"{cleaned}_{workshop_id}.{ext}"
    return f"workshop_{workshop_id}.{ext}"


def clamp_compression_level(value: Any, default: int = 6) -> int:
    """Clamp compression strength to an integer in [0, 9]."""
    try:
        level = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(0, min(9, level))


def create_zip_archive(
    source_dir: Path,
    archive_path: Path,
    workshop_id: str,
    include_root_folder: bool = True,
    compression_level: int = 6,
) -> None:
    """Pack source_dir into a ZIP file at archive_path."""
    level = clamp_compression_level(compression_level)
    prefix = Path(workshop_id) if include_root_folder else Path()
    zip_kwargs: dict[str, Any] = {
        "mode": "w",
        "allowZip64": True,
    }
    if level == 0:
        zip_kwargs["compression"] = zipfile.ZIP_STORED
    else:
        zip_kwargs["compression"] = zipfile.ZIP_DEFLATED
        zip_kwargs["compresslevel"] = level

    with zipfile.ZipFile(archive_path, **zip_kwargs) as zf:
        has_entries = False
        for root, dirs, files in os.walk(source_dir):
            root_path = Path(root)
            rel_root = root_path.relative_to(source_dir)

            if not dirs and not files and rel_root != Path("."):
                arc_dir = (prefix / rel_root).as_posix().rstrip("/") + "/"
                zf.writestr(zipfile.ZipInfo(arc_dir), b"")
                has_entries = True

            for fname in sorted(files):
                fpath = root_path / fname
                arcname = (prefix / rel_root / fname).as_posix()
                zf.write(fpath, arcname=arcname)
                has_entries = True

        if not has_entries and include_root_folder:
            zf.writestr(zipfile.ZipInfo(f"{workshop_id}/"), b"")


def create_7z_archive(
    source_dir: Path,
    archive_path: Path,
    workshop_id: str,
    include_root_folder: bool = True,
    compression_level: int = 6,
) -> None:
    """Pack source_dir into a 7Z file at archive_path using CLI 7z or py7zr."""
    level = clamp_compression_level(compression_level)
    backend_type, backend_ref = detect_7z_backend()
    if backend_type is None or backend_ref is None:
        raise RuntimeError(
            "NO_7Z_TOOL:系统未检测到 7z 命令行工具或 py7zr 模块。"
            "Windows 请安装 7-Zip（如 winget install 7zip.7zip），"
            "Linux 请安装 7zip（如 sudo apt install 7zip / sudo pacman -S 7zip），"
            "或执行 pip install py7zr，也可改用 ZIP 格式。"
        )

    run_kwargs: dict[str, Any] = {"capture_output": True, "text": True}
    if sys.platform == "win32":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    mx_flag = f"-mx={level}"
    if backend_type == "cli":
        if include_root_folder and source_dir.name == workshop_id:
            cmd = [backend_ref, "a", "-t7z", mx_flag, "-mmt=on", str(archive_path), workshop_id]
            cwd = str(source_dir.parent)
        elif include_root_folder:
            with tempfile.TemporaryDirectory(prefix="swp_7z_wrap_") as wrap_dir:
                link_path = Path(wrap_dir) / workshop_id
                try:
                    os.symlink(source_dir, link_path)
                    cmd = [backend_ref, "a", "-t7z", mx_flag, "-mmt=on", "-l", str(archive_path), workshop_id]
                except OSError:
                    shutil.copytree(source_dir, link_path)
                    cmd = [backend_ref, "a", "-t7z", mx_flag, "-mmt=on", str(archive_path), workshop_id]
                proc = subprocess.run(cmd, cwd=wrap_dir, **run_kwargs)
                if proc.returncode != 0:
                    raise RuntimeError(f"7z 压缩失败: {proc.stderr.strip() or proc.stdout.strip()}")
                return
        else:
            cmd = [backend_ref, "a", "-t7z", mx_flag, "-mmt=on", str(archive_path), "."]
            cwd = str(source_dir)

        proc = subprocess.run(cmd, cwd=cwd, **run_kwargs)
        if proc.returncode != 0:
            raise RuntimeError(f"7z 压缩失败: {proc.stderr.strip() or proc.stdout.strip()}")
        return

    import py7zr  # type: ignore[import-not-found]

    arcname = workshop_id if include_root_folder else ""
    if level == 0:
        filters = [{"id": py7zr.FILTER_COPY}]
    else:
        filters = [{"id": py7zr.FILTER_LZMA2, "preset": level}]
    with py7zr.SevenZipFile(archive_path, "w", filters=filters) as szf:
        szf.writeall(source_dir, arcname=arcname)


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_download_handler(archive_path: Path, filename: str, token: str):
    expected_path = f"/download/{token}"
    encoded_name = urllib.parse.quote(filename, safe="")
    file_size = archive_path.stat().st_size

    class DownloadHandler(http.server.BaseHTTPRequestHandler):
        def _send_download_headers(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(file_size))
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"archive.{archive_path.suffix.lstrip('.')}\"; filename*=UTF-8''{encoded_name}",
            )
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def do_HEAD(self) -> None:  # noqa: N802
            if self.path != expected_path:
                self.send_error(404, "Not Found")
                return
            self._send_download_headers()

        def do_GET(self) -> None:  # noqa: N802
            if self.path != expected_path:
                self.send_error(404, "Not Found")
                return
            self._send_download_headers()
            try:
                with archive_path.open("rb") as fh:
                    while True:
                        chunk = fh.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # Browser cancelled or closed the download early.
                return

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Suppress stderr logging so it never interferes with Native Messaging.
            return

    return DownloadHandler


class HostSession:
    """Manages active ephemeral HTTP server and temporary archive directories."""

    def __init__(self) -> None:
        self.temp_dirs: list[Path] = []
        self.server: _ThreadingHTTPServer | None = None
        self.server_thread: threading.Thread | None = None

    def start_file_server(self, archive_path: Path, filename: str) -> str:
        self.stop_file_server()
        token = secrets.token_hex(16)
        handler = _make_download_handler(archive_path, filename, token)
        server = _ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.server = server
        self.server_thread = thread
        return f"http://127.0.0.1:{port}/download/{token}"

    def stop_file_server(self) -> None:
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except OSError:
                pass
            self.server = None
            self.server_thread = None

    def cleanup(self) -> None:
        self.stop_file_server()
        while self.temp_dirs:
            temp_dir = self.temp_dirs.pop()
            shutil.rmtree(temp_dir, ignore_errors=True)


def handle_message(msg: dict[str, Any], session: HostSession) -> tuple[dict[str, Any], bool]:
    """Process one incoming Native Messaging request.

    Returns (response_dict, should_exit).
    """
    action = msg.get("action")
    custom_paths = msg.get("customPaths") or []
    backend_type, _ = detect_7z_backend()
    capabilities = {
        "zip": True,
        "7z": backend_type is not None,
        "sevenZipBackend": backend_type,
    }

    if action == "ping":
        libs = [str(p) for p in discover_steam_libraries(custom_paths)]
        return (
            {
                "ok": True,
                "version": HOST_VERSION,
                "capabilities": capabilities,
                "steamLibraries": libs,
            },
            False,
        )

    if action == "check":
        workshop_id = str(msg.get("workshopId") or "")
        app_id = str(msg.get("appId") or "")
        try:
            found = find_workshop_item(workshop_id, app_id or None, custom_paths)
        except ValueError as exc:
            return ({"ok": False, "errorCode": "INVALID_PARAMS", "error": str(exc)}, False)

        if not found:
            return (
                {
                    "ok": True,
                    "found": False,
                    "capabilities": capabilities,
                },
                False,
            )
        return (
            {
                "ok": True,
                "found": True,
                "capabilities": capabilities,
                **found,
            },
            False,
        )

    if action == "pack":
        workshop_id = str(msg.get("workshopId") or "")
        app_id = str(msg.get("appId") or "")
        title = msg.get("title")
        fmt = str(msg.get("format") or "zip").lower()
        include_root = bool(msg.get("includeRootFolder", True))
        compression_level = clamp_compression_level(msg.get("compressionLevel", 6))

        if fmt not in ("zip", "7z"):
            return (
                {"ok": False, "errorCode": "UNSUPPORTED_FORMAT", "error": f"不支持的压缩格式: {fmt}"},
                False,
            )

        try:
            found = find_workshop_item(workshop_id, app_id or None, custom_paths)
        except ValueError as exc:
            return ({"ok": False, "errorCode": "INVALID_PARAMS", "error": str(exc)}, False)

        if not found:
            return (
                {
                    "ok": False,
                    "errorCode": "NOT_FOUND",
                    "error": f"未在本地 Steam 创意工坊目录找到条目 {workshop_id}，请确认已在 Steam 订阅并下载完成。",
                },
                False,
            )

        source_dir = Path(found["sourcePath"])
        filename = sanitize_filename(title, workshop_id, fmt)
        temp_dir = Path(tempfile.mkdtemp(prefix="steam_ws_packer_"))
        session.temp_dirs.append(temp_dir)
        archive_path = temp_dir / filename

        try:
            if fmt == "zip":
                create_zip_archive(
                    source_dir, archive_path, workshop_id, include_root, compression_level
                )
            else:
                create_7z_archive(
                    source_dir, archive_path, workshop_id, include_root, compression_level
                )
        except RuntimeError as exc:
            if temp_dir in session.temp_dirs:
                session.temp_dirs.remove(temp_dir)
            shutil.rmtree(temp_dir, ignore_errors=True)
            text = str(exc)
            if text.startswith("NO_7Z_TOOL:"):
                return (
                    {
                        "ok": False,
                        "errorCode": "NO_7Z_TOOL",
                        "error": text.split(":", 1)[1],
                    },
                    False,
                )
            return ({"ok": False, "errorCode": "PACK_FAILED", "error": text}, False)
        except Exception as exc:
            if temp_dir in session.temp_dirs:
                session.temp_dirs.remove(temp_dir)
            shutil.rmtree(temp_dir, ignore_errors=True)
            return ({"ok": False, "errorCode": "PACK_FAILED", "error": f"打包失败: {exc}"}, False)

        download_url = session.start_file_server(archive_path, filename)
        archive_size = archive_path.stat().st_size
        return (
            {
                "ok": True,
                "type": "ready",
                "downloadUrl": download_url,
                "filename": filename,
                "size": archive_size,
                "sourcePath": str(source_dir),
                "appId": found["appId"],
                "fileCount": found["fileCount"],
            },
            False,
        )

    if action == "cleanup":
        session.cleanup()
        return ({"ok": True, "type": "cleaned"}, True)

    return ({"ok": False, "errorCode": "UNKNOWN_ACTION", "error": f"未知操作: {action}"}, False)


def main() -> int:
    if sys.platform == "win32":
        import msvcrt  # type: ignore[import-not-found]

        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

    session = HostSession()
    try:
        while True:
            msg = read_native_message()
            if msg is None:
                break
            response, should_exit = handle_message(msg, session)
            write_native_message(response)
            if should_exit:
                break
    except Exception as exc:
        try:
            write_native_message({"ok": False, "errorCode": "HOST_ERROR", "error": str(exc)})
        except Exception:
            pass
        return 1
    finally:
        session.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Unit and end-to-end tests for steam_workshop_packer.py."""

import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import steam_workshop_packer as packer  # noqa: E402


def encode_msg(obj: dict) -> bytes:
    raw = json.dumps(obj).encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def read_msg_from_stream(stream) -> dict:
    raw_len = stream.read(4)
    assert len(raw_len) == 4, f"Expected 4-byte header, got {len(raw_len)} bytes"
    (length,) = struct.unpack("<I", raw_len)
    payload = stream.read(length)
    assert len(payload) == length, "Truncated payload"
    return json.loads(payload.decode("utf-8"))


class PackerUnitTests(unittest.TestCase):
    def test_parse_libraryfolders_vdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            lib1 = tmp_path / "lib1"
            lib2 = tmp_path / "lib2 with space"
            lib1.mkdir()
            lib2.mkdir()
            vdf = tmp_path / "libraryfolders.vdf"
            vdf.write_text(
                f'''"libraryfolders"
{{
\t"0"
\t{{
\t\t"path"\t\t"{lib1}"
\t}}
\t"1"
\t{{
\t\t"path"\t\t"{lib2}"
\t}}
\t"2"
\t{{
\t\t"path"\t\t"{tmp_path / 'nonexistent'}"
\t}}
}}
''',
                encoding="utf-8",
            )
            parsed = packer.parse_libraryfolders_vdf(vdf)
            self.assertEqual(
                {os.path.realpath(p) for p in parsed},
                {os.path.realpath(lib1), os.path.realpath(lib2)},
            )

    def test_find_workshop_item_with_and_without_appid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "SteamLib"
            item_dir = lib / "steamapps" / "workshop" / "content" / "294100" / "123456789"
            (item_dir / "About").mkdir(parents=True)
            (item_dir / "About" / "About.xml").write_text("<ModMetaData/>", encoding="utf-8")

            with mock.patch.object(packer, "DEFAULT_STEAM_ROOTS", []):
                found_exact = packer.find_workshop_item("123456789", "294100", [str(lib)])
                self.assertIsNotNone(found_exact)
                self.assertEqual(found_exact["appId"], "294100")
                self.assertEqual(found_exact["fileCount"], 1)

                found_scan = packer.find_workshop_item("123456789", None, [str(lib)])
                self.assertIsNotNone(found_scan)
                self.assertEqual(found_scan["appId"], "294100")

                missing = packer.find_workshop_item("999999999", "294100", [str(lib)])
                self.assertIsNone(missing)

    def test_create_zip_archive_preserves_files_and_empty_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "12345"
            (src / "sub").mkdir(parents=True)
            (src / "empty_dir").mkdir()
            (src / "root.txt").write_text("hello", encoding="utf-8")
            (src / "sub" / "data.bin").write_bytes(b"\x00\x01\x02\x03")

            out_zip = Path(tmp) / "out.zip"
            packer.create_zip_archive(src, out_zip, "12345", include_root_folder=True)

            with zipfile.ZipFile(out_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("12345/root.txt", names)
                self.assertIn("12345/sub/data.bin", names)
                self.assertIn("12345/empty_dir/", names)
                self.assertEqual(zf.read("12345/root.txt").decode("utf-8"), "hello")
                self.assertEqual(zf.read("12345/sub/data.bin"), b"\x00\x01\x02\x03")

    def test_7z_missing_returns_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "12345"
            src.mkdir()
            (src / "a.txt").write_text("abc", encoding="utf-8")
            out_7z = Path(tmp) / "out.7z"

            with mock.patch.object(packer, "detect_7z_backend", return_value=(None, None)):
                with self.assertRaises(RuntimeError) as ctx:
                    packer.create_7z_archive(src, out_7z, "12345")
                self.assertIn("NO_7Z_TOOL:", str(ctx.exception))

    def test_sanitize_filename(self) -> None:
        name = packer.sanitize_filename('My / Cool: Mod? "Test" <1>', "778899", "zip")
        self.assertEqual(name, "My Cool Mod Test 1_778899.zip")
        fallback = packer.sanitize_filename("///", "778899", "7z")
        self.assertEqual(fallback, "workshop_778899.7z")

    def test_clamp_compression_level(self) -> None:
        self.assertEqual(packer.clamp_compression_level(-3), 0)
        self.assertEqual(packer.clamp_compression_level(0), 0)
        self.assertEqual(packer.clamp_compression_level(9), 9)
        self.assertEqual(packer.clamp_compression_level(42), 9)
        self.assertEqual(packer.clamp_compression_level("bad", default=6), 6)

    def test_zip_compression_levels_stored_and_deflated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "12345"
            src.mkdir()
            (src / "repeat.txt").write_text("A" * 4096, encoding="utf-8")

            stored_zip = Path(tmp) / "stored.zip"
            deflated_zip = Path(tmp) / "deflated.zip"
            packer.create_zip_archive(src, stored_zip, "12345", compression_level=0)
            packer.create_zip_archive(src, deflated_zip, "12345", compression_level=9)

            with zipfile.ZipFile(stored_zip, "r") as zf0:
                info0 = zf0.getinfo("12345/repeat.txt")
                self.assertEqual(info0.compress_type, zipfile.ZIP_STORED)

            with zipfile.ZipFile(deflated_zip, "r") as zf9:
                info9 = zf9.getinfo("12345/repeat.txt")
                self.assertEqual(info9.compress_type, zipfile.ZIP_DEFLATED)
                self.assertLess(deflated_zip.stat().st_size, stored_zip.stat().st_size)

    def test_windows_vdf_escaped_backslashes_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Simulate a libraryfolders.vdf containing escaped backslashes; verify unescaping
            win_lib = Path(tmp) / "SteamLibrary"
            win_lib.mkdir()
            escaped = str(win_lib).replace("\\", "\\\\")
            vdf = Path(tmp) / "libraryfolders.vdf"
            vdf.write_text(f'"0"\n{{\n\t"path"\t\t"{escaped}"\n}}\n', encoding="utf-8")
            parsed = packer.parse_libraryfolders_vdf(vdf)
            self.assertEqual([os.path.realpath(p) for p in parsed], [os.path.realpath(win_lib)])

    def test_windows_7z_program_files_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prog_files = Path(tmp) / "Program Files"
            seven_zip = prog_files / "7-Zip" / "7z.exe"
            seven_zip.parent.mkdir(parents=True)
            seven_zip.write_bytes(b"MZ")

            with (
                mock.patch.object(packer.sys, "platform", "win32"),
                mock.patch.object(packer.shutil, "which", return_value=None),
                mock.patch.dict(os.environ, {"ProgramFiles": str(prog_files)}, clear=False),
            ):
                backend_type, backend_ref = packer.detect_7z_backend()
                self.assertEqual(backend_type, "cli")
                self.assertEqual(backend_ref, str(seven_zip))

    def test_end_to_end_native_messaging_subprocess(self) -> None:
        script_path = Path(__file__).resolve().parent / "steam_workshop_packer.py"
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "SteamLib"
            item_dir = lib / "steamapps" / "workshop" / "content" / "4000" / "556677"
            (item_dir / "lua").mkdir(parents=True)
            (item_dir / "lua" / "init.lua").write_text('print("ok")', encoding="utf-8")

            proc = subprocess.Popen(
                [sys.executable, str(script_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                assert proc.stdin is not None and proc.stdout is not None

                # 1. ping
                proc.stdin.write(encode_msg({"action": "ping", "customPaths": [str(lib)]}))
                proc.stdin.flush()
                ping_res = read_msg_from_stream(proc.stdout)
                self.assertTrue(ping_res["ok"])
                self.assertIn(os.path.realpath(lib), ping_res["steamLibraries"])

                # 2. check
                proc.stdin.write(
                    encode_msg(
                        {
                            "action": "check",
                            "workshopId": "556677",
                            "appId": "4000",
                            "customPaths": [str(lib)],
                        }
                    )
                )
                proc.stdin.flush()
                check_res = read_msg_from_stream(proc.stdout)
                self.assertTrue(check_res["ok"])
                self.assertTrue(check_res["found"])
                self.assertEqual(check_res["fileCount"], 1)

                # 3. pack
                proc.stdin.write(
                    encode_msg(
                        {
                            "action": "pack",
                            "workshopId": "556677",
                            "appId": "4000",
                            "title": "Test Addon",
                            "format": "zip",
                            "customPaths": [str(lib)],
                            "includeRootFolder": True,
                        }
                    )
                )
                proc.stdin.flush()
                pack_res = read_msg_from_stream(proc.stdout)
                self.assertTrue(pack_res["ok"])
                self.assertEqual(pack_res["type"], "ready")
                self.assertEqual(pack_res["filename"], "Test Addon_556677.zip")

                # 4. download via ephemeral HTTP server
                with urllib.request.urlopen(pack_res["downloadUrl"], timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    zip_bytes = resp.read()
                with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                    self.assertEqual(zf.read("556677/lua/init.lua").decode("utf-8"), 'print("ok")')

                # 5. cleanup
                proc.stdin.write(encode_msg({"action": "cleanup"}))
                proc.stdin.flush()
                clean_res = read_msg_from_stream(proc.stdout)
                self.assertTrue(clean_res["ok"])
                self.assertEqual(clean_res["type"], "cleaned")

                exit_code = proc.wait(timeout=5)
                self.assertEqual(exit_code, 0)
            finally:
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()
                if proc.poll() is None:
                    proc.kill()
                proc.wait()


if __name__ == "__main__":
    unittest.main()

"""Finding Codex's command-line program where its apps install it (no PATH from a shell)."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native as N


class CodexLocatorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="telemetry-codex-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        patcher = patch.dict(N._CODEX_FOUND, {"at": None, "path": None})
        patcher.start(); self.addCleanup(patcher.stop)

    def program(self, *parts):
        path = self.home.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        return str(path)

    def test_macos_order_override_path_extensions_newest_first_then_the_chatgpt_app(self):
        older = self.program(".vscode", "extensions", "openai.chatgpt-26.5825.1-darwin-arm64", "bin", "macos-aarch64", "codex")
        newer = self.program(".vscode-insiders", "extensions", "openai.chatgpt-26.51111.2-darwin-arm64", "bin", "macos-aarch64", "codex")
        self.program(".cursor", "extensions", "unrelated.extension-1.0.0", "bin", "macos-aarch64", "codex")
        found = N.codex_candidates(env={"PATH": "/fixture/bin:", "CODEX_BIN": "/fixture/override"},
                                   home=str(self.home), system="darwin", machine="arm64")
        app = "Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
        norm = lambda paths: [os.path.normpath(path) for path in paths]  # the test also runs on Windows
        standalone = str(self.home / ".codex" / "packages" / "standalone" / "current")
        self.assertEqual(norm(found[:7]), norm(["/fixture/override", "/fixture/bin/codex", standalone + "/bin/codex",
                                                standalone + "/codex", newer, older, "/" + app]))
        self.assertIn(os.path.normpath(str(self.home / app)), norm(found))
        self.assertIn(os.path.normpath(str(self.home / ".local" / "bin" / "codex")), norm(found))
        self.assertFalse(any("unrelated" in path for path in found))
        intel = N.codex_candidates(env={}, home=str(self.home), system="darwin", machine="x86_64")
        self.assertIn(os.path.normpath(older.replace("macos-aarch64", "macos-x86_64")), norm(intel))

    def test_windows_uses_codex_exe_on_path_and_the_npm_platform_package(self):
        found = N.codex_candidates(env={"Path": r"C:\Tools;C:\npm", "APPDATA": r"C:\Users\u\AppData\Roaming"},
                                   home=r"C:\Users\u", system="win32", machine="AMD64", store="")
        self.assertEqual(found[:2], [r"C:\Tools\codex.exe", r"C:\npm\codex.exe"])
        self.assertIn(r"C:\Users\u\AppData\Roaming\npm\node_modules\@openai\codex-win32-x64"
                      r"\vendor\x86_64-pc-windows-msvc\bin\codex.exe", found)
        self.assertFalse(any(path.endswith(".cmd") for path in found))

    def test_windows_store_app_then_its_copies_then_the_installer_then_winget_and_scoop(self):
        local = r"C:\Users\u\AppData\Local"
        found = N.codex_candidates(env={"LOCALAPPDATA": local, "APPDATA": r"C:\Users\u\AppData\Roaming",
                                        "CODEX_HOME": r"D:\codex"},
                                   home=r"C:\Users\u", system="win32", machine="ARM64",
                                   store=r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1.0.0_arm64__2p2nqsd0c76g0")
        store = r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1.0.0_arm64__2p2nqsd0c76g0\app\resources\codex.exe"
        programs = local + r"\Programs\OpenAI\Codex\bin\codex.exe"
        standalone = r"D:\codex\packages\standalone\current\bin\codex.exe"
        npm = (r"C:\Users\u\AppData\Roaming\npm\node_modules\@openai\codex\node_modules\@openai"
               r"\codex-win32-arm64\vendor\aarch64-pc-windows-msvc\bin\codex.exe")
        winget = local + r"\Microsoft\WinGet\Links\codex.exe"
        scoop = r"C:\Users\u\scoop\apps\codex\current\bin\codex.exe"
        shim = r"C:\Users\u\scoop\shims\codex.exe"
        order = [found.index(path) for path in (store, programs, standalone, npm, winget, scoop, shim)]
        self.assertEqual(order, sorted(order))
        self.assertEqual(found[0], store)
        scooped = N.codex_candidates(env={"SCOOP": r"E:\scoop"}, home=r"C:\Users\u", system="win32",
                                     machine="AMD64", store="")
        self.assertIn(r"E:\scoop\apps\codex\current\bin\codex.exe", scooped)

    def test_windows_store_lookup_is_none_without_the_registry(self):
        if os.name == "nt":
            self.skipTest("this machine has a registry")
        self.assertIsNone(N._store_codex_root())

    def test_the_installers_releases_follow_its_current_link_newest_first(self):
        older = self.program("ch", "packages", "standalone", "releases", "0.9.0-aarch64-apple-darwin", "bin", "codex")
        newer = self.program("ch", "packages", "standalone", "releases", "0.174.0-aarch64-apple-darwin", "bin", "codex")
        found = N.codex_candidates(env={"CODEX_HOME": str(self.home / "ch")}, home=str(self.home),
                                   system="darwin", machine="arm64")
        current = str(self.home / "ch" / "packages" / "standalone" / "current" / "bin" / "codex")
        norm = lambda paths: [os.path.normpath(path) for path in paths]
        order = [norm(found).index(os.path.normpath(path)) for path in (current, newer, older)]
        self.assertEqual(order, [0, 2, 4])

    @unittest.skipIf(os.name == "nt", "npm puts codex.cmd on a Windows PATH, not a link")
    def test_an_npm_launcher_on_path_gives_way_to_its_native_program(self):
        package = self.home / "prefix" / "lib" / "node_modules" / "@openai" / "codex"
        launcher = package / "bin" / "codex.js"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("#!/usr/bin/env node\n")
        (self.home / "prefix" / "bin").mkdir()
        os.symlink(launcher, self.home / "prefix" / "bin" / "codex")
        found = N.codex_candidates(env={"PATH": str(self.home / "prefix" / "bin")}, home=str(self.home),
                                   system="darwin", machine="arm64")
        real = Path(os.path.realpath(package))
        self.assertEqual(found[:2], [
            str(real / "node_modules" / "@openai" / "codex-darwin-arm64" / "vendor" / "aarch64-apple-darwin" / "bin" / "codex"),
            str(real.parent / "codex-darwin-arm64" / "vendor" / "aarch64-apple-darwin" / "bin" / "codex")])
        self.assertNotIn(str(self.home / "prefix" / "bin" / "codex"), found)

    def test_npm_installs_under_node_version_managers_newest_node_first(self):
        home = self.home
        for parent in (home / ".nvm" / "versions" / "node" / "v18.20.0", home / ".nvm" / "versions" / "node" / "v22.11.0",
                       home / ".asdf" / "installs" / "nodejs" / "20.1.0",
                       home / ".local" / "share" / "mise" / "installs" / "node" / "21.0.0",
                       home / ".local" / "share" / "fnm" / "node-versions" / "v23.0.0" / "installation"):
            parent.mkdir(parents=True)
        found = N.codex_candidates(env={}, home=str(home), system="linux", machine="x86_64")
        native = lambda prefix: os.path.normpath(str(prefix / "lib" / "node_modules" / "@openai" / "codex" / "node_modules" / "@openai"
                                                 / "codex-linux-x64" / "vendor" / "x86_64-unknown-linux-musl" / "bin" / "codex"))
        norm = [os.path.normpath(path) for path in found]
        wanted = [os.path.normpath(str(home / ".local" / "bin" / "codex")),
                  native(home / ".nvm" / "versions" / "node" / "v22.11.0"),
                  native(home / ".nvm" / "versions" / "node" / "v18.20.0"),
                  native(home / ".asdf" / "installs" / "nodejs" / "20.1.0"),
                  native(home / ".local" / "share" / "mise" / "installs" / "node" / "21.0.0"),
                  native(home / ".local" / "share" / "fnm" / "node-versions" / "v23.0.0" / "installation")]
        order = [norm.index(path) for path in wanted]
        self.assertEqual(order, sorted(order))
        volta = os.path.normpath(str(home / ".volta" / "tools" / "image" / "packages" / "@openai" / "codex" / "lib"
                                     / "node_modules" / "@openai" / "codex" / "node_modules" / "@openai" / "codex-linux-x64"
                                     / "vendor" / "x86_64-unknown-linux-musl" / "bin" / "codex"))
        self.assertGreater(norm.index(volta), order[-1])
        self.assertFalse(any("ChatGPT.app" in path for path in found))
        arm = N.codex_candidates(env={}, home=str(home), system="linux", machine="aarch64")
        self.assertTrue(any("aarch64-unknown-linux-musl" in path for path in arm))
        self.assertEqual(N._npm_native("/x", "aix", False, os.path.join), [])

    def test_the_first_runnable_program_is_used_and_cached(self):
        program = self.program(".vscode", "extensions", "openai.chatgpt-1.2.3", "bin", "macos-aarch64", "codex")
        missing = str(self.home / "missing" / "codex")
        with patch.object(N, "codex_candidates", return_value=[missing, program]) as candidates:
            self.assertEqual(N.codex_executable(), program)
            self.assertEqual(N.codex_executable(), program)
            self.assertEqual(candidates.call_count, 1)
        os.remove(program)
        with patch.object(N, "codex_candidates", return_value=[program]):
            self.assertIsNone(N.codex_executable())


if __name__ == "__main__":
    unittest.main()

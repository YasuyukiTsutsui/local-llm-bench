"""OS による分岐の確認。sys.platform を差し替えるだけで、GPU、モデル、Docker は使わない。どの OS でも動く。

  python -X utf8 -m unittest discover -s scripts -p test_osdep.py
"""
import contextlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "local_mode")]
import osdep  # noqa: E402
import check  # noqa: E402
import install_llama  # noqa: E402
import sandbox  # noqa: E402  local_mode/sandbox.py
import serve  # noqa: E402
from config import Config, expand  # noqa: E402

VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               1000.
Pages wired down:                         6400.
"Translation faults":                  1234567.
Pages purgeable:                            64.
Anonymous pages:                           640.
Pages occupied by compressor:              128.
"""


def on(system, machine="arm64"):
    """OS と CPU の種類を差し替える。"""
    both = contextlib.ExitStack()
    both.enter_context(mock.patch("sys.platform", system))
    both.enter_context(mock.patch("platform.machine", lambda: machine))
    return both


class Downloads(unittest.TestCase):
    def test_assets(self):
        with on("win32"):
            self.assertEqual(osdep.llama_assets("b1", "13.5"), ["llama-b1-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"])
            self.assertEqual(osdep.llama_server("d").name, "llama-server.exe")
        with on("darwin"):
            self.assertEqual(osdep.llama_assets("b1"), ["llama-b1-bin-macos-arm64.tar.gz"])
            self.assertEqual(osdep.llama_server("d").name, "llama-server")
        with on("darwin", "x86_64"), self.assertRaises(SystemExit):
            osdep.llama_assets("b1")

    def test_install_on_mac(self):
        """フォルダ入りの tar.gz を、平らにそろえて置く。取得とハッシュは模擬。"""
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "llama-server"
            src.write_text("x")
            made = Path(d) / "a.tar.gz"
            with tarfile.open(made, "w:gz") as t:
                t.add(src, "llama-b1/llama-server")
            digest = "sha256:" + __import__("hashlib").sha256(made.read_bytes()).hexdigest()
            name = "llama-b1-bin-macos-arm64.tar.gz"
            listing = json.dumps({"assets": [{"name": name, "digest": digest, "browser_download_url": "u"}]}).encode()
            cfg = mock.Mock(llama={"version": "b1"}, llama_dir=Path(d) / "out" / "b1")

            def curl(cmd, **_):
                Path(cmd[cmd.index("-o") + 1]).write_bytes(made.read_bytes())

            with on("darwin"), mock.patch.object(install_llama, "Config", lambda: cfg), mock.patch("subprocess.run", curl), \
                    mock.patch("urllib.request.urlopen", lambda _: io.BytesIO(listing)), contextlib.redirect_stdout(io.StringIO()):
                install_llama.main()
            self.assertTrue((cfg.llama_dir / "llama-server").is_file())


class Command(unittest.TestCase):
    def test_serve(self):
        cfg = Config(ROOT / "config.example.mac.toml")
        with on("darwin"):
            mac = serve.command(cfg, cfg.model("cascade3-q4ks"))
        with on("win32"):
            win = serve.command(cfg, cfg.model("cascade3-q4ks"))
        self.assertEqual(Path(mac[0]).name, "llama-server")
        self.assertEqual(Path(win[0]).name, "llama-server.exe")
        self.assertEqual(mac[1:], win[1:])      # 実行ファイル名のほかは同じ
        self.assertNotIn("--n-cpu-moe", mac)
        self.assertNotIn("--load-mode", mac)

    def test_home_is_expanded(self):
        self.assertEqual(expand({"a": ["~/x", 1], "b": "F:/y~/"}), {"a": [os.path.expanduser("~/x"), 1], "b": "F:/y~/"})


class Stop(unittest.TestCase):
    def test_windows_uses_taskkill(self):
        with on("win32"), mock.patch("subprocess.run") as run:
            osdep.kill_tree(42)
        self.assertEqual(run.call_args.args[0], ["taskkill", "/T", "/F", "/PID", "42"])

    def test_mac_kills_descendants_only(self):
        ps = mock.Mock(stdout="  1 0\n 42 1\n 43 42\n 44 43\n 50 1\n")
        with on("darwin"), mock.patch("subprocess.run", return_value=ps), mock.patch("os.kill") as kill:
            osdep.kill_tree(42)
        self.assertEqual([c.args[0] for c in kill.call_args_list], [42, 43, 44])

    def test_docker_start(self):
        with on("darwin"), mock.patch("subprocess.Popen") as p:
            osdep.start_docker()
        self.assertEqual(p.call_args.args[0], ["open", "-a", "Docker"])
        with on("win32"), mock.patch("subprocess.Popen") as p:
            osdep.start_docker()
        self.assertTrue(p.call_args.args[0][0].endswith("Docker Desktop.exe"))


class Memory(unittest.TestCase):
    def test_vm_stat(self):
        self.assertEqual(osdep.parse_vm_stat(VM_STAT), (6400 + 640 - 64 + 128) * 16384 // 2**20)
        self.assertIsNone(osdep.parse_vm_stat("読めない出力"))

    def test_missing_values_are_null(self):
        with on("darwin"), mock.patch("subprocess.check_output", side_effect=OSError):
            self.assertIsNone(osdep.gpu_memory_mib())
            self.assertIsNone(osdep.shared_memory_mib())
        with on("win32"):
            self.assertIsNone(osdep.shared_memory_mib())
        self.assertIsNone(check.larger(None, None))
        self.assertEqual(check.larger(None, 3), 3)

    def test_check_output(self):
        """check.py が残す項目。サーバーと回答は模擬。"""
        answer = {"answer": "a", "finish_reason": "stop", "timings": None, "first_token_s": 1, "first_answer_s": 1, "total_s": 1}

        @contextlib.contextmanager
        def running(cfg, m):
            yield 0.0, None

        for system, has_memory in (("darwin", True), ("win32", False)):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "results").mkdir()
                with on(system), mock.patch.object(check, "ROOT", Path(d)), mock.patch.object(check, "running", running), \
                        mock.patch.object(check, "ask", lambda *a, **k: answer), mock.patch.object(check, "host_info", lambda: {"os": system}), \
                        mock.patch.object(check, "Config", lambda: Config(ROOT / "config.example.mac.toml")), \
                        mock.patch("sys.argv", ["check.py"]), contextlib.redirect_stdout(io.StringIO()), \
                        mock.patch("subprocess.check_output", lambda c, **k: VM_STAT if c == ["vm_stat"] else "100\n"):
                    check.main()
                out = json.loads(next((Path(d) / "results").glob("check-*.json")).read_text(encoding="utf-8"))
            self.assertEqual("memory_mib" in out, has_memory)
            self.assertEqual(out["vram_mib"]["peak"], None if has_memory else 100)


class Records(unittest.TestCase):
    def test_names_and_mixing(self):
        with on("darwin"):
            self.assertEqual(osdep.result_name("work-bench"), "work-bench-mac")
            self.assertEqual(osdep.other_os([{}]), "Windows")      # host のない記録は Windows
            self.assertIsNone(osdep.other_os([{"host": {"os": "macOS"}}]))
        with on("win32"):
            self.assertEqual(osdep.result_name("work-bench"), "work-bench")
            self.assertIsNone(osdep.other_os([{}]))
            self.assertEqual(osdep.other_os([{"host": {"os": "macOS"}}]), "macOS")

    def test_no_names_in_host_info(self):
        import getpass
        import platform
        text = json.dumps(osdep.host_info(), ensure_ascii=False)
        for secret in (getpass.getuser(), platform.node()):
            self.assertNotIn(secret.lower(), text.lower())
        self.assertEqual(osdep.hide_home(f"ログ: {Path.home()}/a.log"), "ログ: ~/a.log")


class Summaries(unittest.TestCase):
    def test_host_in_summaries(self):
        sys.path.append(str(ROOT / "bench"))
        import browser_tasks
        import report
        host = {"os": "macOS", "chip": "Apple M9", "memory_gb": 64}
        row = {"model": "m", "task": "form", "cat": "c", "level": 1, "round": 1, "seed": 1, "seconds": 1.0, "turns": 1,
               "ok": True, "commands": [], "tries": [{"ok": True, "note": "", "s": 1}], "output": {}, "host": host}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "results.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
            report.build(d)
            self.assertIn("Apple M9", (Path(d) / "summary.html").read_text(encoding="utf-8"))
            with mock.patch.object(browser_tasks, "OUT", Path(d)):
                self.assertIn("Apple M9", browser_tasks.report([row, {**row, "host": None}], "s"))


class Sandbox(unittest.TestCase):
    def args(self, system, d):
        conf = {"image": "i:1", "memory": "1g", "cpus": 1, "keep_home": d, "sandbox_home": d}
        p = Path(d) / "proj"
        p.mkdir(exist_ok=True)
        with on(system):
            return sandbox.run_args(p, conf, 1234, {}, ["true"], home=Path(d) / "home", keep=Path(d) / "keep")

    def test_limits_are_the_same(self):
        with tempfile.TemporaryDirectory() as d:
            win, mac = self.args("win32", d), self.args("darwin", d)
        drop = lambda a: [x for x in a if not x.startswith(("local-llm-sandbox-", "GIT_CONFIG_"))]
        extra = [x for x in mac if x.startswith("GIT_CONFIG_")]
        self.assertEqual(len(extra), 3)
        self.assertEqual(len(mac), len(win) + 6)      # 足すのは git の環境変数だけで、制限は同じ
        self.assertEqual([x for x in drop(mac) if x != "-e"], [x for x in drop(win) if x != "-e"])

    def test_private_folders(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as t:
            user = Path(d).resolve()
            (user / "Library" / "x").mkdir(parents=True)
            (user / "work").mkdir()
            with on("darwin"), mock.patch("pathlib.Path.home", lambda: user), mock.patch("tempfile.gettempdir", lambda: t):
                sandbox.folder(str(user / "work"))
                for bad in (user / "Library", user / "Library" / "x", user):
                    with self.assertRaises(RuntimeError):
                        sandbox.folder(str(bad))
                self.assertEqual(osdep.fold(user / "LIBRARY"), osdep.fold(user / "library"))


if __name__ == "__main__":
    unittest.main()

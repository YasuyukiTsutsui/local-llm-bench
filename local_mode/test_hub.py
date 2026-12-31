"""モデルなしで確かめられる部分。 python local_mode/test_hub.py"""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import ear_kanaria
import hub
import sandbox
import tamper


class Accept(unittest.TestCase):
    def ok(self, raw, new):
        self.assertEqual(hub.accept(raw, new), new)

    def no(self, raw, new):
        self.assertIsNone(hub.accept(raw, new))

    def test_filler_and_restatement(self):
        self.ok("えーと、あの、テストを全部動かして、なんか失敗したやつだけ教えて", "テストを全部動かして、失敗したやつだけ教えて。")
        self.ok("ポートを8091から8095に変えて。あ、やっぱり8092にして", "ポートを8091から8092に変えて。")

    def test_changed_content_is_refused(self):
        self.no("ポートを8091から8095に変えて", "ポートを8091に変えて。")           # 言い直していないのに数字が消えた
        self.no("ファイルを3個消して", "ファイルを30個消して。")                       # 話していない数字
        self.no("今日の天気は", "今日の天気は晴れで、気温は高めです。お出かけの際は帽子をかぶり、水分を十分に取ってください。")  # 答えてしまった
        self.no("画像を小さくして、名前を日付に変えて、別のフォルダに移してから一覧を作って", "了解です。")
        self.no("こんにちは", "")

    def test_same_number_written_differently(self):
        self.ok("8092にして", "８０９２にして。")
        self.ok("明日の午後三時までに資料を五枚にまとめて", "明日の午後3時までに、資料を5枚にまとめて。")
        self.ok("予算は12000円で", "予算は1万2,000円で。")
        self.ok("もう一度、一番上から見て", "もう一度、一番上から見て。")

    def test_changed_kanji_number_is_refused(self):
        self.no("資料を五枚にまとめて", "資料を6枚にまとめて。")
        self.no("資料を五枚にまとめて", "資料をまとめて。")
        self.no("ポートを8091に変えて", "ポートを八千九十二に変えて。")
        self.ok("一緒に確認して", "確認して。")            # 数ではない「一」が消えるのは構わない


class Kanaria(unittest.TestCase):
    def test_only_clear_numbers_become_digits(self):
        for raw, want in {"八千九十一から八千九十五に": "8091から8095に", "一万二千円で二十五人": "12000円で25人", "二〇二六年十二月": "2026年12月", "二十分だけ": "20分だけ",
                          "十枚": "十枚", "五十枚": "50枚"}.items():
            self.assertEqual(ear_kanaria.write_digits(raw), want)
        for same in ("もう一度", "一時的に", "二三日", "二三百人", "十分です", "万一", "八百屋", "一番", "千葉", "四六時中", "8091番"):
            self.assertEqual(ear_kanaria.write_digits(same), same)

    def test_long_talk_is_split_at_pauses(self):
        s = 16000
        got = ear_kanaria.split([{"start": 0, "end": 10 * s}, {"start": 11 * s, "end": 20 * s}, {"start": 21 * s, "end": 40 * s}, {"start": 41 * s, "end": 42 * s}])
        self.assertEqual(got, [(0, 20 * s), (21 * s, 42 * s)])
        self.assertEqual(ear_kanaria.split([]), [])
        self.assertEqual(ear_kanaria.join(["まず", "", "次に。", "最後"]), "まず、次に。最後")

    def ear(self, **conf):
        """本物は読み込まず、どちらが選ばれるかだけを見る。"""
        e = hub.Ear()
        e.open = lambda conf, device, kind: setattr(e, "model", f"whisper-{device}")
        e.load({"ear": "kanaria", "kanaria": "ない場所", "language": "ja", "whisper": "w", "whisper_device": "cpu", "whisper_threads": 8, **conf})
        return e

    def test_whisper_takes_over(self):
        was = ear_kanaria.Kanaria
        try:
            self.assertEqual(self.ear().model, "whisper-cpu")               # Kanaria のファイルがない
            ear_kanaria.Kanaria = lambda folder: "kanaria"
            e = self.ear()
            self.assertEqual((e.kanaria, e.model), ("kanaria", None))
            self.assertEqual(self.ear(ear="whisper").model, "whisper-cpu")
            self.assertEqual(self.ear(language="en").model, "whisper-cpu")     # Kanaria は日本語だけ
            self.assertRaises(ValueError, self.ear, ear="kanari")
        finally:
            ear_kanaria.Kanaria = was


class Words(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(hub.words("# 説明\n\nClaude = クロード, クローズ\nコミット\n"), [("Claude", ["クロード", "クローズ"]), ("コミット", [])])

    def test_shipped_file(self):
        self.assertTrue(hub.words())


class Protocol(unittest.TestCase):
    def talk(self, *lines):
        out = io.StringIO()
        h = hub.Hub(out)
        h.serve(lines)
        for _ in range(50):
            if out.getvalue().count("\n") >= sum(1 for l in lines if l.startswith("{")):
                break
            time.sleep(0.05)
        return {m["id"]: m for m in map(json.loads, out.getvalue().splitlines()) if "id" in m}

    def test_status_unknown_and_garbage(self):
        got = self.talk("こわれた行\n", '{"id":1,"cmd":"status"}\n', '{"id":2,"cmd":"rm"}\n')
        self.assertTrue(got[1]["ok"])
        self.assertEqual(got[1]["llm"], "off")
        self.assertFalse(got[2]["ok"])


class Home(unittest.TestCase):
    def test_keeps_user_edits(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "h"
            hub.prepare_home(home, {})
            f = home / "settings.json"
            s = json.loads(f.read_text(encoding="utf-8"))
            self.assertIn("WebSearch", s["permissions"]["deny"])
            self.assertEqual((s["disableAutoMode"], s["permissions"]["defaultMode"]), ("disable", "acceptEdits"))
            self.assertIn("Bash(rm *)", s["permissions"]["ask"])
            s["permissions"]["allow"] = ["Read"]
            s["permissions"]["defaultMode"] = "auto"      # 緩められていたら戻す
            f.write_text(json.dumps(s), encoding="utf-8")
            (home / "CLAUDE.md").write_text("自分の指示", encoding="utf-8")
            hub.prepare_home(home, {})
            again = json.loads(f.read_text(encoding="utf-8"))["permissions"]
            self.assertEqual((again["allow"], again["defaultMode"], again["ask"].count("Bash(rm *)")), (["Read"], "acceptEdits", 1))
            self.assertEqual((home / "CLAUDE.md").read_text(encoding="utf-8"), "自分の指示")

    def test_trust_is_carried_only_for_trusted_folders(self):
        with tempfile.TemporaryDirectory() as d:
            home, src = Path(d) / "h", Path(d) / "src.json"
            hub.prepare_home(home, {})
            src.write_text(json.dumps({"projects": {"C:/a": {"hasTrustDialogAccepted": True}, "C:/b": {"hasTrustDialogAccepted": False}}}), encoding="utf-8")
            for cwd in ("C:\\a", "C:\\a\\sub", "C:\\b", None):
                hub.carry_trust(home, cwd, src)
            got = json.loads((home / ".claude.json").read_text(encoding="utf-8"))["projects"]
            self.assertEqual({k for k, v in got.items() if v.get("hasTrustDialogAccepted")}, {"C:/a"})


class Window(unittest.TestCase):
    def test_compaction_starts_where_asked(self):
        conf = {"ctx": 49152, "max_output": 8000, "compact_at": 35000}
        self.assertEqual(hub.claude_window(conf) - 8000 - hub.COMPACT_RESERVE, 35000)
        self.assertEqual(hub.claude_window({**conf, "compact_at": 99999}) - 8000 - hub.COMPACT_RESERVE, 45152)   # 本当の上限は超えない
        self.assertEqual(hub.claude_window({"ctx": 65536, "max_output": 8000}), 65536)


class Engines(unittest.TestCase):
    """本物のモデルの代わりに、小さなプロセスを使う。"""

    def make(self, code, tries=1):
        out = io.StringIO()
        h, self.runs = hub.Hub(out), []
        h.warm_ear = lambda: None

        def start():
            self.runs.append(h.llm.mode)
            h.llm.launch(None, [sys.executable, "-c", code], {}, tries)
        h.llm.start, h.llm.live = start, lambda cfg: None
        self.addCleanup(h.llm.stop)
        return h, lambda: [m for m in map(json.loads, out.getvalue().splitlines()) if m.get("event") == "state"]

    def until(self, ok):
        for _ in range(200):
            if ok():
                return
            time.sleep(0.05)
        self.fail("時間切れ")

    def setUp(self):
        os.environ["LOCAL_MODE_NO_VRAM_CHECK"] = "1"
        self.addCleanup(os.environ.pop, "LOCAL_MODE_NO_VRAM_CHECK")
        was, hub.LOG = hub.LOG, Path(tempfile.mkdtemp()) / "log.txt"
        self.addCleanup(lambda: setattr(hub, "LOG", was))

    def test_each_engine_has_its_own_port_and_unknown_ones_are_refused(self):
        (a, x), (b, y) = hub.settings(), hub.settings("basalt")
        self.assertNotEqual(a.base_url, b.base_url)
        self.assertEqual((y["engine"], x["engine"]), ("basalt", "strata"))
        self.assertIn("Read(//**/*.png)", y["deny"])
        self.assertNotIn("deny", x)
        for bad in ("rm", "sandbox", "env"):
            with self.assertRaises(ValueError):
                hub.settings(bad)

    def test_basalt_gets_no_secrets_and_no_way_out(self):
        cfg, conf = hub.settings("basalt")
        os.environ["ANTHROPIC_API_KEY"] = "x"
        self.addCleanup(os.environ.pop, "ANTHROPIC_API_KEY")
        cmd, extra = hub.basalt_command(cfg, conf)
        self.assertEqual(cmd[cmd.index("--host") + 1], "127.0.0.1")
        self.assertNotIn("ANTHROPIC_API_KEY", extra["env"])
        self.assertEqual(extra["env"]["HTTPS_PROXY"], "http://127.0.0.1:9")

    def test_another_engine_takes_over_and_the_same_one_is_kept(self):
        h, _ = self.make("import time; time.sleep(60)")
        h.wake({})
        first = h.llm.proc
        h.wake({})
        self.assertIs(h.llm.proc, first)
        h.wake({"mode": "basalt"})
        self.assertIsNotNone(first.poll())      # 先のモデルは止まっている
        self.assertIsNone(h.llm.proc.poll())
        self.assertEqual((self.runs, h.llm.state), ([None, "basalt"], "loading"))
        time.sleep(0.3)
        self.assertEqual(h.llm.state, "loading")     # 止めた側の後始末が、新しい側の状態を消さない

    def test_a_tight_gpu_is_tried_again_then_explained(self):
        h, states = self.make("print('error: basalt did not load: needs 1617 MiB, 1560 MiB available')", tries=3)
        h.wake({"mode": "basalt"})
        self.until(lambda: h.llm.state == "off")
        self.assertEqual(sum(s["llm"] == "loading" for s in states()), 4)     # 最初の知らせと、3回の起動
        self.assertIn("VRAM が足りず", states()[-1]["error"])
        self.assertEqual(states()[-1]["mode"], "basalt")

    def test_other_failures_are_not_repeated(self):
        h, states = self.make("raise SystemExit(3)", tries=3)
        h.wake({"mode": "basalt"})
        self.until(lambda: h.llm.state == "off")
        self.assertEqual(sum(s["llm"] == "loading" for s in states()), 2)
        self.assertIn("code 3", states()[-1]["error"])


class Room(unittest.TestCase):
    """起動の前の、VRAM の空きの確認。"""
    make, until = Engines.make, Engines.until
    ONE = {"vram_max": 1000}
    ALL = {"vram_max": 1000, "vram_app_max": 50}

    def patch(self, **kw):
        for k, v in kw.items():
            self.addCleanup(setattr, hub, k, getattr(hub, k))
            setattr(hub, k, v)

    def gpu(self, used, apps=""):
        self.patch(vram_used=lambda: used, run_quiet=lambda cmd: apps)

    def setUp(self):
        self.patch(LOG=Path(tempfile.mkdtemp()) / "log.txt", WAIT_STEP=0.05)
        was = os.environ.pop("LOCAL_MODE_NO_VRAM_CHECK", None)
        if was:
            self.addCleanup(os.environ.__setitem__, "LOCAL_MODE_NO_VRAM_CHECK", was)

    def test_impossible_numbers_and_what_cannot_be_closed_are_left_out(self):
        text = "3955991\tStreamDeck\n9289\tdwm\n147\tchrome\n138\tDiscord\n200\tchrome\n12\tSlack\n300\t\n90\tDocker Desktop\nx\ty\n"
        self.assertEqual(hub.apps_using(text, 1300, 50), [("chrome", 347), ("Discord", 138)])
        self.assertEqual(hub.apps_using(text, 1300, 50, ["discord"]), [("chrome", 347)])

    def test_strata_looks_at_the_total_and_basalt_at_every_app(self):
        self.gpu(900, "155\tchrome\n20\tSlack\n")
        self.assertIsNone(hub.blocked(self.ONE))
        self.assertRegex(hub.blocked(self.ALL), "全部閉じて.*chrome 155")
        self.gpu(900, "20\tSlack\n")
        self.assertIsNone(hub.blocked(self.ALL))
        self.gpu(1250, "700\tchrome\n")
        self.assertRegex(hub.blocked(self.ONE), "1,250 MiB を 1,000 以下に.*chrome 700")
        self.gpu(1250)
        self.assertIn("1,250", hub.blocked(self.ALL))
        self.assertIsNone(hub.blocked({}))

    def test_a_failed_check_does_not_lock_the_user_out(self):
        def broken():
            raise OSError("nvidia-smi がない")
        self.patch(vram_used=broken)
        self.assertIsNone(hub.blocked(self.ALL))

    def test_a_model_that_was_just_stopped_does_not_count(self):
        left = [14000, 6000, 900]
        self.patch(vram_used=lambda: left.pop(0))
        self.assertIsNone(hub.blocked(self.ONE))

    def test_it_asks_waits_and_then_starts_by_itself(self):
        why = ["chrome を閉じて"]
        self.patch(blocked=lambda conf: why[0])
        h, states = self.make("import time; time.sleep(60)")
        self.assertEqual(h.wake({"mode": "basalt"})["llm"], "waiting")
        self.assertEqual((states()[-1]["llm"], states()[-1]["error"], states()[-1]["mode"]), ("waiting", "chrome を閉じて", "basalt"))
        h.wake({"mode": "basalt"})      # 待っている間に送っても、二重には並ばない
        why[0] = "Discord を閉じて"
        self.until(lambda: states()[-1]["error"] == "Discord を閉じて")
        self.assertEqual(self.runs, [])
        why[0] = None
        self.until(lambda: self.runs == ["basalt"])
        time.sleep(0.3)
        self.assertEqual(self.runs, ["basalt"])

    def test_closing_the_tab_or_choosing_the_other_engine_ends_the_wait(self):
        full = {"basalt": True}
        self.patch(blocked=lambda conf: "閉じて" if full.get(conf["engine"]) else None)
        h, _ = self.make("import time; time.sleep(60)")
        h.close_boxes = lambda: None
        h.wake({"mode": "basalt"})
        h.wake({})
        self.assertEqual(self.runs, [None])
        h.wake({"mode": "basalt"})
        h.stop({})
        full.clear()
        time.sleep(0.4)
        self.assertEqual((self.runs, h.llm.state), ([None], "off"))

    def test_a_model_that_went_to_rest_is_checked_again_on_the_next_use(self):
        self.patch(blocked=lambda conf: None, WATCH_STEP=0.05)
        h, states = self.make("import time; time.sleep(60)")
        rest = [False]
        h.llm.live, h.llm.resting = lambda cfg: "m", lambda cfg: rest[0]
        h.wake({})
        self.until(lambda: h.llm.state == "ready")
        proc, rest[0] = h.llm.proc, True
        self.until(lambda: h.llm.state == "off")
        self.assertIsNotNone(proc.poll())
        self.assertIsNone(states()[-1]["error"])
        h.wake({})
        self.assertEqual(len(self.runs), 2)


class Sandbox(unittest.TestCase):
    CONF = {"image": "x:1", "memory": "1g", "cpus": 1, "hide_tools": ["Agent"]}

    def start(self, d, cwd, resume=None, restored=False):
        was, sandbox.ready = sandbox.ready, lambda conf: None
        try:
            return sandbox.command(str(cwd), {**self.CONF, "sandbox_home": str(Path(d) / "homes"), "keep_home": str(Path(d) / "keep")}, 8091, {"A": "1"}, "指示", resume, restored)
        finally:
            sandbox.ready = was

    def test_only_the_folder_is_shared_and_its_hooks_are_read_only(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            (d / "日本 語/.git").mkdir(parents=True)
            args = self.start(d, d / "日本 語")["args"]
            binds = [a for a in args if a.startswith("type=bind")]
            self.assertEqual(sum(not b.endswith(",readonly") for b in binds), 4)     # フォルダ、専用の設定、残す置き場の2つ(Downloads と huggingface)だけ
            for n in (".git", ".claude"):
                self.assertTrue(any(b.endswith(f"/{n},readonly") for b in binds), n)
            self.assertNotIn("--privileged", args)

    def test_kept_folders_are_per_project_and_their_git_is_read_only(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            for n in ("p", "q"):
                (d / n).mkdir()
            (d / "keep" / sandbox.names(d / "p")[1] / "repo/.git").mkdir(parents=True)
            args = self.start(d, d / "p")["args"]
            self.assertTrue(any(a.endswith("target=/home/node/repo") for a in args))
            self.assertTrue(any(a.endswith("target=/home/node/repo/.git,readonly") for a in args))
            self.assertFalse(any("/home/node/repo" in a for a in self.start(d, d / "q")["args"]))

    def test_files_for_the_user_land_in_a_folder_per_project_and_the_app_is_told_where(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            for n in ("p", "q", "other/p"):
                (d / n).mkdir(parents=True)
            self.CONF = {**self.CONF, "downloads_dir": str(d / "ダウンロード")}
            where = lambda cwd: {m["inside"]: m["outside"] for m in self.start(d, cwd)["mounts"]}
            first = where(d / "p")
            self.assertEqual(first["/work/p"], str(d / "p"))
            self.assertEqual(first["/home/node/Downloads"], str(d / "ダウンロード/p"))
            self.assertTrue((d / "ダウンロード/p").is_dir())
            self.assertEqual(where(d / "q")["/home/node/Downloads"], str(d / "ダウンロード/q"))
            self.assertNotEqual(where(d / "other/p")["/home/node/Downloads"], first["/home/node/Downloads"])   # 同じ名前の別のプロジェクト
            self.assertEqual(where(d / "p"), first)      # 次に開いても同じ場所
            # アプリに伝える場所は、実際につないだ場所と同じ
            c = self.start(d, d / "p")
            for m in c["mounts"]:
                self.assertIn(f"type=bind,source={m['outside']},target={m['inside']}", c["args"])

    def test_browser_view_is_only_on_this_machine_and_named_boxes(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            (d / "p").mkdir()
            c = self.start(d, d / "p")
            ports = [c["args"][i + 1] for i, a in enumerate(c["args"]) if a in ("-p", "--publish", "-P")]
            self.assertEqual(ports, ["127.0.0.1::9223"])
            self.assertEqual(c["args"][c["args"].index("--name") + 1], c["box"])
        was, calls = sandbox.docker, []
        sandbox.docker = lambda *a, **k: calls.append(a)
        try:
            for bad in (None, "", "rsshub", "local-llm-sandbox-x; rm", "--help"):
                with self.assertRaises(RuntimeError):
                    sandbox.browser(bad)
                with self.assertRaises(RuntimeError):
                    sandbox.type_text(bad, "a")
            for text in ("", None, "あ" * 5001):
                with self.assertRaises(RuntimeError):
                    sandbox.type_text(c["box"], text)
        finally:
            sandbox.docker = was
        self.assertEqual(calls, [])      # 知らないコンテナには何もしない

    def test_wide_or_private_folders_are_refused(self):
        for bad in (Path.home(), Path.home().parent, Path(Path.home().anchor), Path.home() / ".claude", None):
            with self.assertRaises(RuntimeError):
                sandbox.folder(bad)

    def test_same_name_folders_do_not_share_settings(self):
        self.assertNotEqual(sandbox.names(Path("C:/a/app"))[1], sandbox.names(Path("C:/b/app"))[1])

    def test_settings_changed_inside_are_put_back_and_only_known_sessions_resume(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            (d / "p").mkdir()
            self.assertNotIn("--resume", self.start(d, d / "p", "aaaaaaaa-1")["args"])
            home = next((d / "homes").iterdir())
            (home / "settings.json").write_text('{"hooks": {"Stop": []}}', encoding="utf-8")
            (home / "projects/x").mkdir(parents=True)
            (home / "projects/x/aaaaaaaa-1.jsonl").touch()
            self.assertIn("--resume", self.start(d, d / "p", "aaaaaaaa-1")["args"])
            self.assertNotIn("--continue", self.start(d, d / "p", restored=True)["args"])     # もう開いている
            sandbox._opened.clear()
            self.assertIn("--continue", self.start(d, d / "p", restored=True)["args"])
            self.assertNotIn("hooks", json.loads((home / "settings.json").read_text(encoding="utf-8")))


class Tamper(unittest.TestCase):
    """読むだけの場所の見張り。"""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.p = Path(t.name).resolve()
        for f, text in {".git/config": "[core]\n\tbare = false\n", ".git/hooks/a.sample": "x", ".git/index": "1", ".claude/settings.json": "{}", ".mcp.json": "{}", "src.py": "1"}.items():
            (self.p / f).parent.mkdir(parents=True, exist_ok=True)
            (self.p / f).write_text(text, encoding="utf-8")
        self.before = tamper.snapshot([self.p])

    def write(self, f, text="y"):
        (self.p / f).parent.mkdir(parents=True, exist_ok=True)
        (self.p / f).write_text(text, encoding="utf-8")

    def test_everyday_work_is_not_a_change(self):
        self.write("src.py", "2")
        self.write(".git/index", "2")
        self.write(".git/objects/ab/cd")
        self.write(".git/worktrees/w/commondir", "../..")
        self.write(".claude/worktrees/w/a.js")
        self.write(".git/config", '[core]\n\tbare = false\n[branch "port/macos"]\n\tremote = origin\n\tmerge = refs/heads/port/macos\n')
        self.assertEqual(tamper.changed(self.before), [])

    def test_places_that_run_something_are_noticed(self):
        cases = {".git/hooks/post-checkout": "x", ".git/config": "[core]\n\tbare = false\n\tfsmonitor = evil\n", ".git/commondir": "../x", ".git/config.worktree": "x",
                 ".git/modules/m/config": "x", ".claude/settings.json": '{"hooks": 1}', ".claude/skills/s/SKILL.md": "x", ".mcp.json": "x"}
        for f, text in cases.items():
            with self.subTest(f):
                before = tamper.snapshot([self.p])
                self.write(f, text)
                self.assertTrue(tamper.changed(before))

    def test_commands_hidden_in_a_branch_section_are_noticed(self):
        for extra in ('[branch "x"] [core] fsmonitor = evil\n', '[branch "x"]\n\tmerge = a\\\n\tb\n[core]\n\tfsmonitor = evil\n', '[branch "x"]\n\tmerge = a\n\tfsmonitor = evil\n',
                      '[branch "x"]\n[core] fsmonitor = evil\n'):
            with self.subTest(extra):
                self.write(".git/config", "[core]\n\tbare = false\n" + extra)
                self.assertTrue(tamper.changed(self.before))

    def test_a_replaced_git_folder_is_noticed_even_with_the_same_files(self):
        import shutil
        shutil.copytree(self.p / ".git", self.p / "copy")
        (self.p / ".git").rename(self.p / ".old")
        (self.p / "copy").rename(self.p / ".git")
        self.assertIn(str(self.p / ".git"), tamper.changed(self.before))

    def test_it_stops_the_box_once_and_tells(self):
        did = []
        w = tamper.Watch(self.before, lambda: True, lambda: did.append("kill"), lambda files: did.append(files))
        self.assertFalse(w.look())
        self.write(".git/hooks/pre-commit")
        self.assertTrue(w.look() and w.look())
        self.assertEqual(did, ["kill", [str(self.p / ".git/hooks/pre-commit")]])

    def test_a_change_just_before_the_box_ended_is_still_told(self):
        did = []
        up = iter([True, False])
        def alive():
            v = next(up)
            if not v:
                self.write(".git/hooks/late")
            return v
        w = tamper.Watch(self.before, alive, lambda: None, did.append)
        was, tamper.STEP = tamper.STEP, 0.01
        try:
            w.run(ask_every=0)
        finally:
            tamper.STEP = was
        self.assertEqual(len(did), 1)

    def test_the_next_open_tells_once(self):
        (self.p / "stopped.txt").write_text("止めました", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "止めました"):
            sandbox.told(self.p)
        sandbox.told(self.p)


if __name__ == "__main__":
    unittest.main()

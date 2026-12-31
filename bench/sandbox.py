"""モデルが書いたコードを、ネットにつながらない使い捨てのコンテナの中だけで動かす。"""
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "scripts"))
from osdep import readable_by_container  # noqa: E402

IMAGE = {"py": ("python:3.12-slim", ["python", "-B", "/t/test.py"]), "js": ("node:24-slim", ["node", "/t/test.mjs"])}


def run_test(lang, work, test, timeout=30):
    """(合格か, 出力の末尾) を返す。work は読み取り専用で渡す。"""
    image, cmd = IMAGE[lang]
    name = "llmbench-" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix="llmbench-") as t:
        (Path(t) / ("test.py" if lang == "py" else "test.mjs")).write_text(test, encoding="utf-8", newline="\n")
        readable_by_container(t, work)
        args = ["docker", "run", "--rm", "--name", name, "--network", "none", "--memory", "512m", "--memory-swap", "512m",
                "--cpus", "2", "--pids-limit", "128", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--read-only", "--tmpfs", "/tmp:size=64m", "--user", "1000:1000", "--pull", "never",
                "-v", f"{Path(work).resolve()}:/w:ro", "-v", f"{t}:/t:ro", "-w", "/tmp", image, *cmd]
        try:
            r = subprocess.run(args, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            return False, f"{timeout}秒で終わらなかった"
    out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    if r.returncode == 125:   # Docker 自体の失敗を、モデルの不正解にしない
        raise RuntimeError("Docker: " + out[-300:])
    return r.returncode == 0 and out.splitlines()[-1:] == ["ALL_OK"], out[-1200:]

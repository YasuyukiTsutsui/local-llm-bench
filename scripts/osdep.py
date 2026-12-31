"""OS による違いを集める場所。Windows(これまでの動き)と macOS(Apple Silicon)に対応する。

名前を platform にすると標準ライブラリと重なるので osdep にしている。
テストで OS を差し替えられるように、sys.platform は呼ばれるたびに見る。
"""
import ctypes
import json
import os
import platform
import re
import signal
import struct
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path


def is_mac():
    return sys.platform == "darwin"


def is_windows():
    return sys.platform == "win32"


# ---- llama.cpp の配布物 ----

def llama_server(llama_dir):
    return Path(llama_dir) / ("llama-server.exe" if is_windows() else "llama-server")


def llama_assets(ver, cuda=None):
    """GitHub のリリースから取るファイル名。"""
    if is_windows():
        return [f"llama-{ver}-bin-win-cuda-{cuda}-x64.zip", f"cudart-llama-bin-win-cuda-{cuda}-x64.zip"]
    if is_mac() and platform.machine() == "arm64":
        return [f"llama-{ver}-bin-macos-arm64.tar.gz"]      # Metal(GPU)対応
    sys.exit(f"対応しているのは Windows(CUDA)と Apple Silicon の Mac です(今: {sys.platform} {platform.machine()})")


def unpack(archive, dest):
    if str(archive).endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(dest)
    else:       # macOS 版は .dylib のシンボリックリンクを含む。data フィルターは、展開先の外を指すものを断る
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")


# ---- プロセス ----

def kill_tree(pid):
    """プロセスを、その子孫ごと止める。"""
    if is_windows():
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        return
    kids = {}
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True).stdout
    for line in out.splitlines():
        child, parent = map(int, line.split())
        kids.setdefault(parent, []).append(child)
    todo = [pid]
    for p in todo:      # 見つけた子を後ろに足しながら、孫まで集める
        todo += kids.get(p, [])
    for p in todo:
        try:
            os.kill(p, getattr(signal, "SIGKILL", 9))
        except (ProcessLookupError, PermissionError):
            pass


def start_docker():
    """Docker Desktop を起動する(起動を待たない)。"""
    if is_mac():
        cmd = ["open", "-a", "Docker"]
    else:
        cmd = [str(Path.home() / "AppData/Local/Programs/DockerDesktop/Docker Desktop.exe")]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class _PtyTerminal:
    """netcheck.py 用の擬似端末。winpty.PtyProcess のうち、使う部分だけをまねる。"""

    def __init__(self, cmd, cwd, env, dimensions):
        import fcntl
        import pty
        import termios
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", *dimensions, 0, 0))
        self.proc = subprocess.Popen(cmd, cwd=cwd, env={"TERM": "xterm-256color", **env}, stdin=slave, stdout=slave, stderr=slave,
                                     start_new_session=True, preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        self.fd, self.pid = master, self.proc.pid

    def read(self, n):
        try:
            data = os.read(self.fd, n)
        except OSError:
            raise EOFError from None
        if not data:
            raise EOFError
        return data.decode("utf-8", "replace")

    def write(self, text):
        os.write(self.fd, text.encode())

    def isalive(self):
        return self.proc.poll() is None


def spawn_terminal(cmd, cwd, env, dimensions=(40, 140)):
    if is_windows():
        import winpty
        return winpty.PtyProcess.spawn(cmd, cwd=cwd, env=env, dimensions=dimensions)
    return _PtyTerminal(cmd, cwd, env, dimensions)


def env_keep():
    """ハーネスに渡してよい環境変数のうち、この OS だけで要るもの。"""
    return ("TMPDIR", "LC_ALL", "LC_CTYPE") if is_mac() else ()


# ---- サンドボックス(コンテナ) ----

def private_folders(home):
    """サンドボックスで開かせない場所のうち、この OS だけのもの。"""
    # Library はキーチェーンとブラウザの記録、.config は各種ツールのログイン情報
    return [home / d for d in ("Library", ".config", ".gnupg")] if is_mac() else []


def fold(path):
    """大文字と小文字を区別しないディスクで、書き方を変えてすり抜けられないようにそろえる(macOS の既定)。"""
    return Path(str(path).lower()) if is_mac() else Path(path)


def container_env():
    """コンテナに足す環境変数。イメージの git は Windows 向けの改行変換が入っているので、Mac では打ち消す。"""
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf", "GIT_CONFIG_VALUE_0": "false"} if is_mac() else {}


def readable_by_container(*folders):
    """一時フォルダは持ち主しか読めない(0700)。コンテナの一般ユーザーが読めるようにする(Mac だけ)。"""
    if is_mac():
        for f in folders:
            os.chmod(f, 0o755)


# ---- メモリ ----

def gpu_memory_mib():
    """GPU のメモリの使用量(MiB)。Mac は CPU と GPU でメモリを共有していて、この値がないので None。"""
    if is_mac():
        return None
    out = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], text=True)
    return int(out.split()[0])


SHARED_MEMORY_METHOD = "vm_stat の wired + anonymous - purgeable + compressor。PC 全体の値で、GPU だけの値(VRAM)ではない"


def parse_vm_stat(text):
    """vm_stat の出力から、使っているメモリ(MiB)を出す。読めなければ None。"""
    size = re.search(r"page size of (\d+) bytes", text)
    pages = {k.strip(' "'): int(v) for k, v in re.findall(r"^([^:\n]+):\s+(\d+)\.?$", text, re.M)}
    keys = ("Pages wired down", "Anonymous pages", "Pages purgeable", "Pages occupied by compressor")
    if not size or any(k not in pages for k in keys):
        return None
    wired, anon, purgeable, compressed = (pages[k] for k in keys)
    return (wired + anon - purgeable + compressed) * int(size[1]) // (1024 * 1024)


def shared_memory_mib():
    """共有メモリの使用量(MiB)。Mac だけ。ほかの OS と、取れないときは None。"""
    if not is_mac():
        return None
    try:
        return parse_vm_stat(subprocess.check_output(["vm_stat"], text=True))
    except (OSError, subprocess.SubprocessError):
        return None


# ---- 測った機械 ----

def _run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _windows_memory_gb():
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), *((n, ctypes.c_ulonglong) for n in "abcdefg")]
    s = Status(length=ctypes.sizeof(Status))
    return round(s.a / 2**30) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None


def host_info():
    """結果に残す、OS と機種。ユーザー名、PC の名前、シリアル番号は入れない。取れないものは None。"""
    info = {"os": "macOS" if is_mac() else "Windows" if is_windows() else sys.platform, "os_version": None,
            "arch": platform.machine(), "chip": None, "gpu": None, "memory_gb": None}
    if is_mac():
        mem = _run("sysctl", "-n", "hw.memsize")
        info.update(os_version=platform.mac_ver()[0] or None, chip=_run("sysctl", "-n", "machdep.cpu.brand_string"),
                    model_id=_run("sysctl", "-n", "hw.model"), memory_gb=round(int(mem) / 2**30) if mem else None)
        try:    # 同じチップ名でも GPU のコア数が違う。ほかの項目(画面の情報など)は残さない
            gpu = json.loads(_run("system_profiler", "-json", "SPDisplaysDataType"))["SPDisplaysDataType"][0]
            info.update(gpu=gpu.get("sppci_model"), gpu_cores=gpu.get("sppci_cores"))
        except (TypeError, ValueError, KeyError, IndexError):
            info.update(gpu_cores=None)
    elif is_windows():
        info["os_version"] = platform.version()
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                info["chip"] = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
            info["memory_gb"] = _windows_memory_gb()
        except (ImportError, OSError, AttributeError):
            pass
        info["gpu"] = _run("nvidia-smi", "--query-gpu=name", "--format=csv,noheader")
    return info


def host_label(h):
    if not h:
        return None
    cores = f"(GPU {h['gpu_cores']}コア)" if h.get("gpu_cores") else ""
    return f"{h.get('os')} {h.get('os_version') or ''} / {h.get('chip') or '?'}{cores} / {h.get('gpu') or '?'} / {h.get('memory_gb') or '?'}GB"


def other_os(rows):
    """別の OS で測った記録が混ざっていれば、その OS の名前。host がない記録は、Mac 対応より前(Windows)のもの。"""
    mine = "macOS" if is_mac() else "Windows"
    return next((os_ for r in rows if (os_ := (r.get("host") or {}).get("os", "Windows")) != mine), None)


def result_name(name):
    """結果の置き場の既定の名前。Mac は分けて、Windows の記録を「済んだ分」と数えないようにする。"""
    return f"{name}-mac" if is_mac() else name


def hide_home(text):
    """記録に残す文から、ユーザー名を含むホームフォルダの場所を消す。"""
    return text.replace(str(Path.home()), "~")

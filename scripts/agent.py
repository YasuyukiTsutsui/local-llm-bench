"""ローカルのモデルでハーネスを使う。外部通信は既定で全部拒否し、記録する。

  python scripts/agent.py pi                          今のフォルダで Pi を使う
  python scripts/agent.py opencode --model chips-iq3m --dir D:\\work
  python scripts/agent.py opencode --web              ウェブ検索とページ閲覧を許可する
  python scripts/agent.py chat                        ブラウザのチャット画面だけ使う
"""
import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from config import Config
from netguard import NetGuard
from osdep import env_keep
from serve import running

# 渡してよい環境変数だけを選ぶ。APIキーやトークンはハーネスに見せない
ENV_KEEP = ("SystemRoot", "SystemDrive", "windir", "ComSpec", "PATHEXT", "PATH", "TEMP", "TMP", "OS",
            "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "ProgramFiles", "ProgramFiles(x86)", "ProgramData",
            "TERM", "COLORTERM", "WT_SESSION", "TERM_PROGRAM", "LANG")

PI_GUARD = """// scripts/agent.py が書き出す。ファイル操作を作業フォルダの中に限り、コマンド実行を止める
import * as fs from "node:fs";
import * as path from "node:path";
const real = (p) => {
  let cur = path.resolve(p), rest = [];
  while (!fs.existsSync(cur)) { rest.unshift(path.basename(cur)); const up = path.dirname(cur); if (up === cur) break; cur = up; }
  return path.join(fs.realpathSync(cur), ...rest).toLowerCase();
};
export default function (pi) {
  pi.on("tool_call", async (event, ctx) => {
    if (!["read", "write", "edit", "grep", "find", "ls"].includes(event.toolName))
      return { block: true, reason: "この道具は禁止されています" };
    const root = real(ctx.cwd), raw = String(event.input.path ?? ".").replace(/^@/, "");
    const target = raw.startsWith("~") ? null : real(path.resolve(ctx.cwd, raw));
    if (!target || (target !== root && !target.startsWith(root + path.sep)))
      return { block: true, reason: "作業フォルダの外は使えません" };
  });
}
"""


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def base_env(home, proxy):
    keep = {k.lower() for k in (*ENV_KEEP, *env_keep())}
    env = {k: v for k, v in os.environ.items() if k.lower() in keep}
    env.update(USERPROFILE=str(home), HOME=str(home), APPDATA=str(home / "AppData/Roaming"),
               LOCALAPPDATA=str(home / "AppData/Local"), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_DATA_HOME=str(home / ".local/share"), XDG_STATE_HOME=str(home / ".local/state"),
               XDG_CACHE_HOME=str(home / ".cache"), DO_NOT_TRACK="1", OTEL_SDK_DISABLED="true",
               HTTP_PROXY=proxy, HTTPS_PROXY=proxy, ALL_PROXY=proxy, NO_PROXY="127.0.0.1,localhost,::1")
    for d in ("AppData/Roaming", "AppData/Local"):
        (home / d).mkdir(parents=True, exist_ok=True)
    return env


def rule(effect, action, resource="*"):
    return {"action": action, "resource": resource, "effect": effect}


def setup_opencode(exe, home, url, names, m, opt):
    web = "allow" if opt.web else "deny"
    private = ["*://localhost*", "*://127.*", "*://0.*", "*://10.*", "*://192.168.*", "*://169.254.*", "*://\\[*",
               *(f"*://172.{i}.*" for i in range(16, 32))]
    write(home / ".config/opencode/opencode.json", {
        "$schema": "https://opencode.ai/config.json", "model": f"local/{m.name}",
        "share": "disabled", "update": "disable",
        "policies": [rule("deny", "provider.use"), rule("allow", "provider.use", "local")],
        "providers": {"local": {"name": "llama-server", "package": "@opencode/ai/providers/openai-compatible",
                                "settings": {"baseURL": url + "/v1", "apiKey": "none"},
                                "models": {n: {"name": n, "limit": {"context": opt.ctx, "output": 16000}} for n in names}}},
        "websearch": {"provider": "random"} if opt.web else False,
        "tool_output": {"max_lines": 600, "max_bytes": 20000},
        "compaction": {"auto": True, "background": False, "keep": {"tokens": 8000}, "buffer": "25%"},
        "permissions": [rule("deny", "*"), *(rule("allow", a) for a in ("read", "glob", "grep", "edit", "question")),
                        rule("deny", "read", "*.env"), rule("deny", "external_directory"),
                        rule("ask" if opt.shell else "deny", "shell"),
                        rule(web, "websearch"), rule(web, "webfetch"), *(rule("deny", "webfetch", p) for p in private)]})
    env = dict(OPENCODE_DISABLE_PROJECT_CONFIG="1", OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_AUTOUPDATE="1",
               OPENCODE_DISABLE_FREE_MODELS="1", OPENCODE_DISABLE_CLAUDE_CODE="1")
    return ([exe, "run", "--standalone", *opt.prompt] if opt.prompt else [exe, "--standalone"]), env


def setup_pi(exe, home, url, names, m, opt):
    d = home / "agent"
    image = ["text", "image"] if m.mmproj else ["text"]
    write(d / "models.json", {"providers": {"local": {
        "baseUrl": url + "/v1", "api": "openai-completions", "apiKey": "none",
        "models": [{"id": n, "input": image, "contextWindow": opt.ctx, "maxTokens": 16000} for n in names]}}})
    write(d / "settings.json", {"defaultProvider": "local", "defaultModel": m.name, "enableAnalytics": False,
                                "defaultProjectTrust": "never", "defaultTools": ["read", "write", "edit", "grep", "find", "ls"]})
    write(home / "guard.ts", PI_GUARD)
    cmd = [exe, "--agent-dir", str(d), "--offline", "--no-approve", "--no-extensions", "--no-mcp", "--no-skills",
           "-e", str(home / "guard.ts"), "--tools", "read,write,edit,grep,find,ls", "--model", f"local/{m.name}"]
    return cmd + (["-p", *opt.prompt] if opt.prompt else []), dict(PI_OFFLINE="1", PI_SKIP_VERSION_CHECK="1")


def setup_goose(exe, home, url, names, m, opt):
    tools = ["write", "edit", "tree"] + (["shell"] if opt.shell else [])
    off = ["analyze", "todo", "apps", "chatrecall", "extensionmanager", "scheduler", "summon", "summarize", "code_execution", "tom"]
    ext = {"developer": {"type": "platform", "name": "developer", "display_name": "Developer", "description": "",
                         "enabled": True, "bundled": True, "available_tools": tools}}
    ext.update({n: {"type": "platform", "name": n, "display_name": n, "description": "", "enabled": n == "analyze",
                    "bundled": True, "available_tools": []} for n in off})
    write(home / "config/config.yaml", {   # JSON は YAML としても読める
        "GOOSE_TELEMETRY_ENABLED": False, "GOOSE_MODE": "approve", "extensions": ext})
    write(home / "config/permission.yaml", {"user": {
        "always_allow": ["tree", "analyze"], "ask_before": ["write", "edit", "shell"], "never_allow": []}})
    env = dict(GOOSE_PATH_ROOT=str(home), GOOSE_PROVIDER="openai", GOOSE_MODEL=m.name, OPENAI_HOST=url,
               OPENAI_API_KEY="none", GOOSE_CONTEXT_LIMIT=str(opt.ctx), GOOSE_DISABLE_KEYRING="1",
               GOOSE_TELEMETRY_ENABLED="false", GOOSE_MODE="approve", GOOSE_DISABLE_SESSION_NAMING="true",
               SECURITY_PROMPT_ENABLED="true")
    return [exe] + (["run", "-t", " ".join(opt.prompt)] if opt.prompt else ["session"]), env


SETUP = {"opencode": setup_opencode, "pi": setup_pi, "goose": setup_goose}


def prepare(cfg, name, m, url, proxy, opt):
    """設定を書き出し、(コマンド, 環境変数) を返す。設定は毎回作り直すので、書き換えられても残らない。"""
    conf = cfg.raw["agents"]
    home = Path(conf["home_dir"]) / name
    names = list(cfg.raw["models"])
    cmd, extra = SETUP[name](conf[name], home, url, names, m, opt)
    return cmd, {**base_env(home, proxy), **extra}


@contextlib.contextmanager
def model_server(cfg, m):
    """同じモデルのサーバーが動いていれば使い、なければ起動して終わりに止める。"""
    try:
        with urllib.request.urlopen(cfg.base_url + "/v1/models", timeout=2) as r:
            live = json.load(r)["data"][0]["id"]
    except OSError:
        live = None
    if live == m.name:
        yield
    elif live:
        sys.exit(f"別のモデル({live})が起動中です。それを終了してから、やり直してください。")
    else:
        print(f"{m.name} を読み込んでいます...", flush=True)
        with running(cfg, m):
            yield


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("harness", choices=[*SETUP, "chat"])
    p.add_argument("prompt", nargs="*", help="書くと1回だけ実行して終わる。省くと対話")
    p.add_argument("--model", help="config.toml の active の代わりに使うモデル名")
    p.add_argument("--dir", default=".", help="作業フォルダ")
    p.add_argument("--web", action="store_true", help="ウェブ検索とページ閲覧を許可する(opencode だけ)")
    p.add_argument("--shell", action="store_true", help="1回ずつ確認したうえでのコマンド実行を許可する(opencode と goose)")
    opt = p.parse_args()
    if opt.web and opt.harness != "opencode":
        p.error("--web は opencode だけで使えます")
    if opt.shell and opt.harness not in ("opencode", "goose"):
        p.error("--shell は opencode と goose だけで使えます(Pi には実行前の確認がないため)")
    cfg = Config()
    conf = cfg.raw["agents"]
    m = cfg.model(opt.model)
    opt.ctx = conf["ctx"]
    m.settings.update(ctx=conf["ctx"], reasoning_effort=conf["reasoning_effort"])
    work = Path(opt.dir).resolve()
    if not work.is_dir():
        p.error(f"フォルダがありません: {work}")
    with model_server(cfg, m):
        if opt.harness == "chat":
            print(f"ブラウザで {cfg.base_url} を開いてください。Ctrl+C で終了します。", flush=True)
            with contextlib.suppress(KeyboardInterrupt):
                while True:
                    time.sleep(1)
            return
        log = Path(conf["log_dir"]) / f"{opt.harness}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with NetGuard(log, allow_web=opt.web) as guard:
            cmd, env = prepare(cfg, opt.harness, m, cfg.base_url, guard.url, opt)
            with contextlib.suppress(KeyboardInterrupt):
                subprocess.run(cmd, cwd=work, env=env)
            print(f"\n外部への通信: 許可 {guard.hosts(True) or 'なし'} / 拒否 {guard.hosts(False) or 'なし'}")
            if guard.events:
                print(f"記録: {log}")


if __name__ == "__main__":
    main()

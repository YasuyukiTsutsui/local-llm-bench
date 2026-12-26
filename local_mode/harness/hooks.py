"""ローカル LLM のタブで Claude Code が呼ぶフック。コンテナの中で動く。

  route  送った文から仕事の種類を見て、合う手順書(recipes/)を1つだけ渡す。利用者が呼び出す必要はない
  guard  作業のファイルを外のサイトへ上げるコマンドを止める
  gate   終わろうとしたときに、できたものを機械で確かめる。だめなら理由を返して続けさせる(回数に上限あり)
どれも、自分の失敗で作業を止めない。
"""
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("HARNESS_STATE", "/tmp/harness"))
NAMES = {"app": "アプリ作り", "research": "調べもの", "fix": "コードの修正", "browse": "ブラウザ操作"}
MAX_BLOCKS = 7
CONDITIONS = 6      # アプリの設計書に要る、完成の条件の数
SPEC, NOTES, SOURCES = Path("/tmp/spec.md"), Path("/tmp/research/notes.md"), Path("/tmp/research/sources")

THING = r"(アプリ|ゲーム|サイト|ホームページ|ウェブページ|webページ|ランディングページ|\blp\b|ツール|ダッシュボード|シミュレータ|シミュレーション|電卓|タイマー|カレンダー|エディタ|html|画面|\bui\b|\bapps?\b|\bgames?\b|website|web ?site)"
MAKE = r"(作って|作り|作る|作成|作れ|つくって|つくり|開発|実装|制作|組んで|欲しい|ほしい|\bmake\b|\bbuild\b|\bcreate\b|\bdevelop\b)"
CODE = r"(バグ|不具合|コード|関数|テスト|リファクタ|コンパイル|ビルド|スクリプト|リポジトリ|実装|ソース|例外|スタックトレース|型エラー|\bbug\b|\bcode\b|\btests?\b|refactor|\b\w+\.(py|js|ts|tsx|jsx|css|html|java|go|rs|c|cpp|cs|php|rb|vue|sql|json|ya?ml|sh|ps1)\b(?<!next\.js)(?<!node\.js)(?<!vue\.js)(?<!three\.js)(?<!llama\.cpp)(?<!whisper\.cpp))"
FIX = r"(直して|直せ|なおして|修正|動かない|動きません|落ちる|おかしい|エラー|追加して|足して|変えて|変更して|対応して|改善して|\bfix\b|\badd\b)"
SEEK = r"(調べ|調査|リサーチ|情報収集|キャッチアップ|芋づる|一次情報|一次資料|先行研究|論文|文献|最新(の)?(動向|情報|ニュース|版|状況)|比較して|比べて|根拠|出典|ソースは|本当(なの|に)?[??]|違いは|相場|市場|評判|事例|research|investigate|look up|find out|latest)"
VIEW = r"(開いて|見てきて|アクセスして|ログイン|クリック|ボタンを押|フォーム|予約|申し込|カートに|サイトで|ページで|ブラウザ|スクショ|スクリーンショット|!天気)"
URL = r"https?://"


TWEAK = r"(くして|にして|ようにして|増やして|減らして|消して|外して|付けて|つけて|入れて|戻して|足りない|見にくい|見づらい|使いにくい|ダサい|(して|なって)(ほしい|欲しい))"


def kind_of(text):
    """文から仕事の種類を選ぶ。はっきりしないときは None(手順書を渡さない)。"""
    t = unicodedata.normalize("NFKC", text).lower()
    t = re.sub(r"```.*?```", " ", t, flags=re.S)[:4000]
    if re.match(r"\s*[/!#⧉<]", t):
        return None
    has = lambda p: re.search(p, t)
    made = re.search(THING + r"[^。\n]{0,14}?" + MAKE, t) or re.search(MAKE + r"[^。\n]{0,8}" + THING, t)
    if made and not re.search(r"(作った|作られ|作り方|作る方法|作れる?(の|か|ん))", t):
        # 今あるものに足す話なら修正。作るものがはっきりしていれば新規
        return "fix" if re.search(r"(この|今の|既存の)(アプリ|ゲーム|サイト|コード|プロジェクト)", t) else "app"
    if has(VIEW) and (has(URL) or not has(CODE)):
        return "browse"
    if has(FIX) and (has(CODE) or not has(SEEK)):
        return "fix"
    if has(SEEK):
        return "fix" if has(CODE) and not has(URL) else "research"
    return None


def load(sid):
    try:
        return json.loads((STATE / f"{sid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(sid, state):
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / f"{sid}.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def sid_of(msg):
    return re.sub(r"[^\w-]", "", str(msg.get("session_id") or "none"))[:64]


def code_here(cwd):
    marks = ("package.json", "pyproject.toml", "requirements.txt", "Cargo.toml", "go.mod", "Makefile", ".git", "src")
    return any((Path(cwd) / m).exists() for m in marks) or any(Path(cwd).glob("*.py")) or any(Path(cwd).glob("*.js"))


def route(msg):
    sid, state = sid_of(msg), load(sid_of(msg))
    kind = kind_of(msg.get("prompt") or "")
    if kind == "fix" and state.get("kind") not in ("app", "fix") and not code_here(msg.get("cwd") or "."):
        kind = None      # 直すコードがない
    if not kind and state.get("kind") == "app" and re.search(TWEAK, msg.get("prompt") or ""):
        kind = "app"     # 「ボタンを大きくして」など、作ったものへの注文
    if kind == "fix" and state.get("kind") == "app":
        kind = "app"     # いま作ったものへの直し。手順は同じ
    new = kind and kind not in state.get("given", [])
    if new and kind == "app":
        SPEC.unlink(missing_ok=True)      # 前の会話の設計書で通さない
    state.update(again=not new, polished=not new, kind=kind or state.get("kind"), now=kind, start=time.time(), blocks=0, seen={}, looked=False, given=[*state.get("given", []), *([kind] if new else [])])
    save(sid, state)
    (STATE / "effort").write_text(os.environ.get("APP_EFFORT", "") if kind == "app" else "", encoding="utf-8")      # 読むのは effort.js
    if not kind:
        return None
    if new:
        text = (HERE / "recipes" / f"{kind}.md").read_text(encoding="utf-8")
        text = f"この依頼は「{NAMES[kind]}」と見た。次の手順で進める。依頼と合わなければ、手順は無視してよい。手順の話は利用者にしない。\n\n{text}"
    else:
        text = f"この依頼も、前に渡した「{NAMES[kind]}」の手順で進める(要約で消えていたら /harness/recipes/{kind}.md を読む)。直したあとも、必ずもう一度確かめる。"
    return {"systemMessage": f"{NAMES[kind]}の手順で進めます", "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}


UPLOAD = re.compile(r"\bcurl\b[^\n|;&]*?(\s-T\s|\s--upload-file\b|\s(-F|--form)\s*['\"]?[^\s'\"]*=@|\s(-d|--data|--data-binary|--data-raw)\s*['\"]?@)|\bwget\b[^\n|;&]*--post-file|\b(scp|rsync|sftp|ftp)\b\s|\bgh\s+gist\s+create\b|\b(surge|ngrok|localtunnel|cloudflared|vercel|netlify)\b", re.I)


def conditions():
    try:
        s = SPEC.read_text(encoding="utf-8")
    except OSError:
        return 0
    return len(re.findall(r"^\s*(?:[-*]\s*)?(?:\*\*)?\d+[.)、:]", s, re.M)) if "見た目" in s else 0


def guard(msg):
    given = msg.get("tool_input") or {}
    cmd = str(given.get("command") or "")
    page = str(given.get("file_path") or "").endswith((".html", ".htm")) and msg.get("tool_name") == "Write" or re.search(r">\s*['\"]?[^\s'\"]+\.html?\b", cmd) and "<<" in cmd
    if page and load(sid_of(msg)).get("now") == "app" and conditions() < CONDITIONS:
        why = f"画面を書く前に、設計を {SPEC} に書く。「使う人」「画面」「見た目」と、番号つきの完成の条件を{CONDITIONS}個以上。書き方は {HERE}/recipes/app.md の 1。"
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}
    if UPLOAD.search(cmd) and not re.search(r"\bcurl\b[^\n]*https?://(127\.0\.0\.1|localhost)\b", cmd):
        why = "ファイルを外のサイトへ送ることはできない。利用者に渡すものは /home/node/Downloads に置き、絶対パスを書く(利用者はそれを押して開ける)。外へ上げる必要があるなら、利用者に自分でしてもらう。別の方法で送ろうとしない。"
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}
    return None


def turn(path):
    """この依頼のあとの記録。[(道具の名前, 入力)], 最後の答え。"""
    calls, last = [], ""
    try:
        rows = [json.loads(s) for s in Path(path).read_text(encoding="utf-8").splitlines() if s.strip()]
    except (OSError, ValueError, TypeError):
        return calls, last
    for r in rows:
        c = (r.get("message") or {}).get("content")
        if r.get("type") == "user" and not r.get("isMeta") and (isinstance(c, str) or any(b.get("type") == "text" for b in c or [])):
            text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if b.get("type") == "text")
            if "hook feedback" not in text[:60].lower():
                calls, last = [], ""
        if r.get("type") == "assistant":
            for b in c or []:
                if b.get("type") == "tool_use":
                    calls.append((b["name"], b.get("input") or {}))
                elif b.get("type") == "text":
                    last = b["text"]
    return calls, last


SKIP = {"node_modules", ".git", ".claude", "dist", "build", "coverage", "vendor", ".venv", "venv", "__pycache__", "huggingface"}


def fresh_pages(cwd, since, budget=4000):
    """この依頼の間に書かれた HTML。新しい順。"""
    out = []
    for root in {str(cwd), "/home/node/Downloads"}:
        for d, dirs, files in os.walk(root):
            dirs[:] = [n for n in dirs if n not in SKIP and d[len(root):].count(os.sep) < 4]
            for f in files:
                budget -= 1
                if budget < 0:
                    break
                if f.lower().endswith((".html", ".htm")):
                    p = Path(d, f)
                    try:
                        if p.stat().st_mtime >= since - 1:
                            out.append(p)
                    except OSError:
                        pass
    return sorted(out, key=lambda p: -p.stat().st_mtime)


def checked(p):
    """今の中身について、check-app をかけた控え。"""
    try:
        rows = [json.loads(s) for s in (STATE / "checked.jsonl").read_text(encoding="utf-8").splitlines()]
    except (OSError, ValueError):
        return []
    return [r for r in rows if r["file"] == str(p.resolve()) and abs(r["mtime"] - p.stat().st_mtime * 1000) < 2]


def needs_server(p):
    s = p.read_text(encoding="utf-8", errors="replace")[:20000]
    return bool(re.search(r'<script[^>]+type=["\']module["\'][^>]+src=["\']/', s) or re.search(r'(src|href)=["\']/(?!/)', s)) and any((d / "package.json").exists() for d in (p.parent, p.parent.parent))


def gate_app(state, since, cwd, calls):
    pages = [p for p in fresh_pages(cwd, since) if not needs_server(p)][:3]
    ran = " ".join(str(i.get("command", "")) for n, i in calls if n == "Bash")
    # 取ってきたページや報告書の HTML は対象にしない。作ると頼まれたときか、中にスクリプトがあるものだけ
    pages = [p for p in pages if state.get("now") == "app" or "<script" in p.read_text(encoding="utf-8", errors="replace")]
    for p in pages:
        rows = checked(p)
        if not rows:
            subprocess.run(["check-app", str(p)], capture_output=True, timeout=100)
            rows = checked(p)
        # 同じ中身を、テストつきとなしで調べていれば、テストつきの結果で見る
        row = next((r for r in reversed(rows) if r["test"]), rows[-1] if rows else None)
        if row and not row["ok"]:
            return f"{p} を開いて調べたら、まだ問題がある。直して `check-app {p}` で確かめる。\n" + "\n".join("- " + s for s in row["bad"])
        if row and state.get("now") == "app" and p == pages[0]:
            need = max(CONDITIONS, min(conditions(), 10)) if not state.get("again") else 1
            if row["test"] < need:
                return f"{p} は開けるが、完成の条件のうち確かめたのは{row['test']}個({need}個以上要る)。{SPEC} の条件ごとに /tmp/test.mjs へ check を書き、`check-app {p} --test /tmp/test.mjs` を通す。書き方は /harness/recipes/app.md の 3。"
            if not state.get("polished"):
                state["polished"] = True
                look = subprocess.run(["check-app", str(p), "--look"], capture_output=True, text=True, timeout=60).stdout
                return ("条件は通った。渡す前に1回だけ、初めて使う人の目で見直す。下は、今の画面の並び(スマホの幅)。\n" + look[:2200] +
                        "\n1. 見た目: 折り返して崩れた数字、詰まりすぎや空きすぎ、初期のままのボタン、題材に合わない色を直す。"
                        "\n2. 次のうち、まだないものから、この題材に効くものを3つ以上足す: " + (GAME if re.search(r"<canvas|requestAnimationFrame", p.read_text(encoding="utf-8", errors="replace")) else TOOL) + "。"
                        "\n3. 足したものの check も /tmp/test.mjs に足す。\n"
                        f"直したら `check-app {p} --test /tmp/test.mjs` をもう一度通し、できたものの説明を書いて終える。")
    if state.get("now") == "app" and not pages and not any(n in ("Write", "Edit") for n, _ in calls) and not re.search(r"check-app|npm |node |python", ran):
        return "作ると頼まれたのに、まだ何も作っていない。質問で止まらず、足りない所は自分で決めて作る。"
    return None


CODE_FILE = re.compile(r"\.(py|js|mjs|cjs|ts|tsx|jsx|vue|svelte|java|go|rs|c|cc|cpp|cs|php|rb|kt|swift|sh|ps1|sql)$", re.I)


def gate_code(calls):
    """コードを変えたあとに、何も動かさずに終わろうとしていないか。"""
    edit = max((i for i, (n, a) in enumerate(calls) if n in ("Write", "Edit", "MultiEdit") and CODE_FILE.search(str(a.get("file_path", ""))) and not str(a.get("file_path", "")).startswith("/tmp/")), default=None)
    if edit is None:
        return None
    ran = [str(a.get("command", "")) for n, a in calls[edit + 1:] if n == "Bash"]
    if any(re.search(r"\b(test|tests|pytest|unittest|node|python3?|npm|npx|pnpm|yarn|go|cargo|make|java|mvn|gradle|dotnet|php|ruby|bash|sh|tsc|check-app)\b", c) for c in ran):
        return None
    return "コードを変えたあと、まだ動かして確かめていない。テストか短いコマンドで動きを見てから終える。動かせないなら、確かめていないことを答えに書く。"


def flat(s):
    return re.sub(r"[\s*_`|\\]+", "", unicodedata.normalize("NFKC", s)).lower()


def quotes():
    """控えの引用を、保存した原文と照らす。(合った数, 合わないもの)"""
    good, wrong = 0, []
    try:
        text = NOTES.read_text(encoding="utf-8")
    except OSError:
        return 0, []
    for name, line, quote in re.findall(r"([\w.-]+\.(?:md|txt)):(\d+)[^「\n]*「([^\n]+)」", text):
        try:
            rows = (SOURCES / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            rows = []
        n, want = int(line), flat(quote)
        if len(want) >= 8 and want in flat(" ".join(rows[max(0, n - 4):n + 4])):
            good += 1
        else:
            wrong.append(f"{name}:{line}「{quote[:60]}」")
    return good, wrong


GAME = "始める前の画面と遊び方 / 残り回数(1回の失敗で終わらない) / 面が進むと難しくなる / 助けになるアイテム / 当たったときの粒や揺れ / 効果音(WebAudio、消せる) / 最高点の保存 / 一時停止 / スマホの指での操作"
TOOL = "0件のときの案内 / 押したあとの知らせ / 直す・取り消す / 絞り込みか検索 / 一目で分かる図やまとめ / 書き出しと読み込み / よく使う入力を1回で済ませる / キーボードだけで入力"
WORDS = re.compile(r"[A-Za-z][\w.+-]{2,}|[ァ-ヶー]{3,}|[一-龠]{2,}")


def look_against(asked):
    """これまでの検索でよく使った語で、うまくいかないという報告を引いてみる。"""
    count = {}
    for q in asked:
        for w in {re.sub(r"[-.]?\d+(\.\d+)*$", "", w.lower()) or w for w in WORDS.findall(q)} - {"github", "issue", "issues", "release", "site", ""}:      # 名前の後ろの番号は、書き方が揺れるので落とす
            count[w] = count.get(w, 0) + 1
    top = sorted(count, key=lambda w: -count[w])
    latin = [w for w in top if w.isascii() and len(w) > 2][:3]
    if len(latin) >= 2:
        tries = [["-g", " ".join([*latin[:n], "crash"])] for n in range(len(latin), 1, -1)]      # 狭い順に2通り
    else:
        tries = [[" ".join([*top[:3], "問題点"])]]
    runs = []
    for t in tries:
        try:
            runs.append(subprocess.Popen(["search", *t, "4"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8"))
        except OSError:
            pass
    out, end = [], time.time() + 25
    for r in runs:
        try:
            out.append(r.communicate(timeout=max(1, end - time.time()))[0].strip()[:1800])
        except subprocess.TimeoutExpired:
            r.kill()
    out = "\n\n".join(o for o in out if o)
    return "\n\n試しに引いた結果(関係のあるものは、原文を取って読む):\n" + out if out else ""


AGAINST = re.compile(r"不具合|問題|失敗|落ち|できない|使えない|動かない|欠点|デメリット|注意|批判|反論|反証|訂正|撤回|誤り|嘘|リスク|危険|苦情|悪い|\b(issues?|bugs?|crash\w*|errors?|fail\w*|broken|not work\w*|unsupported|problems?|limitations?|risks?|vs|against|debunk\w*|criticism|retract\w*)\b", re.I)


def gate_research(calls, last, state):
    cmds = " ".join(str(a.get("command", "")) for n, a in calls if n == "Bash")
    opened = set(re.findall(r"https?://[^\s\"'<>)]+", cmds)) | {str(a.get("url", "")) for n, a in calls if n == "WebFetch"}
    try:
        got = set((STATE.parent / "research/got.txt").read_text(encoding="utf-8").split())
    except OSError:
        got = set()
    pages = got | {str(a.get("url", "")) for n, a in calls if n == "WebFetch"} | {u for u in opened if "playwright-cli" in cmds and "search" not in u}
    key = lambda u: re.sub(r"^https?://(www\.)?|[#?].*$|/+$", "", u.lower())
    cited = {u.rstrip(".,、。)」") for u in re.findall(r"https?://[^\s\"'<>)」)]+", last)}
    if not pages:
        return "原文を1つも開かずに答えている。`search` で探し、`get-page` で原文を取って読んでから答える。"
    if not cited:
        return "答えに元のページの URL がない。主張ごとに、読んだ原文の URL を付ける。"
    known = {key(u) for u in pages}
    strange = [u for u in cited if key(u) not in known]
    if strange:
        return "答えに、開いていないページの URL がある。`get-page` で原文を取って中身を確かめるか、答えから外す。\n" + "\n".join("- " + u[:160] for u in strange[:5])
    asked = re.findall(r"\bsearch\s+([^;\n|&]+)", cmds)
    if not state.get("looked") and not any(AGAINST.search(q) for q in asked):
        state["looked"] = True      # 結果はここで渡すので、2回は言わない
        return "結論に反する話を、まだ探していない。`search \"語 不具合\"` や `search -g \"英語の語 crash\"` のように、うまくいかない・違うという報告を探して原文を読み、答えに反映する(なければ「探した範囲では見つからなかった」と書く)。" + look_against(asked)
    good, wrong = quotes()
    if wrong:
        return f"{NOTES} の引用が、原文のその行にない。原文を見直し、書かれているとおりに写す。違っていたら、答えのほうも直す。\n" + "\n".join("- " + w for w in wrong[:5])
    if good < 3:
        return f"根拠の控えが足りない(合っている引用 {good}個、3個以上要る)。答えの大事な主張ごとに、{NOTES} へ `- 主張 — 名前.md:行 「原文をそのまま写した文」` と書く。引用で支えられない主張は、答えから外すか「推測」と書く。"
    return None


def gate(msg):
    sid = sid_of(msg)
    state = load(sid)
    if state.get("blocks", 0) >= MAX_BLOCKS or not state.get("start"):
        return None
    calls, last = turn(msg.get("transcript_path"))
    last = msg.get("last_assistant_message") or last
    why = gate_app(state, state["start"], msg.get("cwd") or ".", calls)
    if not why:
        why = gate_code(calls)
    if not why and state.get("now") == "research":
        why = gate_research(calls, last, state)
    if not why:
        return None
    # 同じ理由は2回まで。直せないものに時間を使わせない
    key, seen = why[:60], state.get("seen", {})
    if seen.get(key, 0) >= 2:
        return None
    state.update(blocks=state.get("blocks", 0) + 1, seen={**seen, key: seen.get(key, 0) + 1})
    save(sid, state)
    tail = "" if state["blocks"] < MAX_BLOCKS else "\n\n直しきれないときは、残っている問題を答えに正直に書いて終える。"
    # ないと、最後の返事が「指摘の点を直しました」だけになり、読んだ人に答えが分からない
    whole = "\n\n最後の返事は、いま初めて読む利用者に向けて、" + ("結論と根拠の全体を" if state.get("now") == "research" else "できたもの・使い方・置き場所・確かめたことを") + "もう一度まとめて書く。この指摘、見直し、確認の作業には触れない。"
    return {"decision": "block", "reason": why + tail + whole}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        msg = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        out = {"route": route, "guard": guard, "gate": gate}[sys.argv[1]](msg)
        if out:
            print(json.dumps(out, ensure_ascii=False))
    except Exception as e:      # noqa: BLE001  フックの失敗で、会話を止めない
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

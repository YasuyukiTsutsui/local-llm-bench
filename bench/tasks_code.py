"""コードの課題。files=渡すファイル、test=隠しテスト、solution=模範解答(課題自体の検査用)。"""

PY_HEAD = "import sys, json\nsys.path.insert(0, '/w')\n"
CODE = []


def add(**t):
    t.setdefault("lang", "py")
    t.setdefault("kind", "code")
    CODE.append(t)


add(id="fix-pager", cat="不具合の修正", level=1,
    prompt="""pager.py の一覧表示が壊れています。直してください。
- page(items, number, size) は1始まりのページ番号を取り、そのページの要素を返す。範囲外は空のリスト。
- total_pages(count, size) は必要なページ数を返す。0件なら0。
- label(user) は「名前 (メール)」を返す。メールが None か空なら名前だけ。
- size が1未満なら、page も total_pages も ValueError にする。""",
    files={"pager.py": '''def page(items, number, size):
    start = number * size
    return items[start:start + size]


def total_pages(count, size):
    return count // size


def label(user):
    return user["name"] + " (" + user["email"].strip() + ")"
'''},
    test=PY_HEAD + '''from pager import page, total_pages, label
x = list(range(1, 11))
def eq(a, b, m): assert a == b, f"{m}: 期待 {b!r} / 実際 {a!r}"
eq(page(x, 1, 4), [1, 2, 3, 4], "1ページ目"); eq(page(x, 3, 4), [9, 10], "最後のページ")
eq(page(x, 4, 4), [], "範囲外"); eq(page(x, 0, 4), [], "0ページ目"); eq(page(x, -1, 4), [], "負のページ")
eq([total_pages(n, 4) for n in (0, 1, 4, 5, 8)], [0, 1, 1, 2, 2], "ページ数")
eq(label({"name": "田中", "email": "a@b.jp"}), "田中 (a@b.jp)", "label"); eq(label({"name": "田中", "email": None}), "田中", "メールなし")
eq(label({"name": "田中", "email": ""}), "田中", "空のメール")
for f in (lambda: page(x, 1, 0), lambda: total_pages(5, 0), lambda: total_pages(5, -2)):
    try: f()
    except ValueError: pass
    else: raise AssertionError("size が1未満でも ValueError にならない")
print("ALL_OK")
''',
    solution={"pager.py": '''def _check(size):
    if size < 1:
        raise ValueError("size")


def page(items, number, size):
    _check(size)
    if number < 1:
        return []
    return items[(number - 1) * size:number * size]


def total_pages(count, size):
    _check(size)
    return (count + size - 1) // size


def label(user):
    return f"{user['name']} ({user['email']})" if user["email"] else user["name"]
'''})

add(id="fix-nan", cat="不具合の修正", level=2,
    prompt="""音声モデルの学習で loss が NaN になります。features.py と trainer.py を調べて直してください。外部ライブラリは使えません。
期待する動作:
- log_mel(frames): 各値の常用対数。1e-10 より小さい値(0や負の値を含む)は 1e-10 とみなす。
- normalize(frames): 全体の平均0・標準偏差1(母標準偏差)にする。標準偏差が 1e-6 未満なら、すべて 0.0 にする。空のリストは空のまま返す。
- Trainer.step(loss, grads): loss か grads のどれかが有限でない場合は、重みを変えずに skipped を1増やし False を返す。
  それ以外は、勾配全体のL2ノルムが max_norm を超えるときだけ比率を保って縮めてから更新し、True を返す。渡された grads は書き換えない。
- Trainer.mean_loss(): 採用した step の loss の平均。1件もなければ None。""",
    files={"features.py": '''import math


def log_mel(frames):
    return [[math.log10(v) if v else 0.0 for v in f] for f in frames]


def normalize(frames):
    values = [v for f in frames for v in f]
    mean = sum(values) / len(values)
    std = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
    return [[(v - mean) / std for v in f] for f in frames]
''', "trainer.py": '''import math


class Trainer:
    def __init__(self, weights, lr=0.1, max_norm=1.0):
        self.weights, self.lr, self.max_norm = list(weights), lr, max_norm
        self.skipped, self.losses = 0, []

    def step(self, loss, grads):
        self.losses.append(loss)
        if loss != loss:
            self.skipped += 1
            return False
        norm = math.sqrt(sum(g * g for g in grads))
        for i in range(len(grads)):
            grads[i] = grads[i] * self.max_norm / norm
            self.weights[i] -= self.lr * grads[i]
        return True

    def mean_loss(self):
        return sum(self.losses) / len(self.losses)
'''},
    test=PY_HEAD + '''import math
from features import log_mel, normalize
from trainer import Trainer
def near(a, b, m): assert abs(a - b) < 1e-9, f"{m}: 期待 {b} / 実際 {a}"
r = log_mel([[100.0, 0.0, -3.0, 1e-20]])[0]
for a, b in zip(r, (2, -10, -10, -10)): near(a, b, "log_mel")
n = normalize([[1.0, 2.0], [3.0, 4.0]]); f = [v for x in n for v in x]
near(sum(f), 0, "平均"); near(sum(v * v for v in f) / 4, 1, "分散")
assert normalize([[5.0, 5.0], [5.0]]) == [[0.0, 0.0], [0.0]], "一定値の normalize が全部 0.0 にならない"
assert normalize([]) == [], "空の normalize"
assert normalize([[], []]) == [[], []], "空のフレームだけの normalize"
t = Trainer([1.0, 1.0], lr=0.1, max_norm=1.0); assert t.mean_loss() is None, "mean_loss は最初 None"
g = [3.0, 4.0]; assert t.step(2.0, g) is True; assert g == [3.0, 4.0], "渡した grads を書き換えている"
near(t.weights[0], 1 - 0.06, "縮めた更新"); near(t.weights[1], 1 - 0.08, "縮めた更新")
t.step(4.0, [0.1, 0.0]); near(t.weights[0], 0.94 - 0.01, "小さい勾配はそのまま使う")
t.step(3.0, [0.0, 0.0])
w = list(t.weights)
for l, g in ((float("nan"), [1.0, 1.0]), (float("inf"), [1.0, 1.0]), (1.0, [float("nan"), 1.0]), (1.0, [1.0, float("-inf")])):
    assert t.step(l, g) is False, f"loss={l} grads={g} を採用している"
assert t.weights == w and t.skipped == 4, "無効な step で重みか skipped がおかしい"
near(t.mean_loss(), 3.0, "mean_loss")
print("ALL_OK")
''',
    solution={"features.py": '''import math


def log_mel(frames):
    return [[math.log10(max(v, 1e-10)) for v in f] for f in frames]


def normalize(frames):
    values = [v for f in frames for v in f]
    if not values:
        return [list(f) for f in frames]
    mean = sum(values) / len(values)
    std = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
    if std < 1e-6:
        return [[0.0 for _ in f] for f in frames]
    return [[(v - mean) / std for v in f] for f in frames]
''', "trainer.py": '''import math


class Trainer:
    def __init__(self, weights, lr=0.1, max_norm=1.0):
        self.weights, self.lr, self.max_norm = list(weights), lr, max_norm
        self.skipped, self.losses = 0, []

    def step(self, loss, grads):
        if not all(map(math.isfinite, [loss, *grads])):
            self.skipped += 1
            return False
        norm = math.sqrt(sum(g * g for g in grads))
        scale = self.max_norm / norm if norm > self.max_norm else 1.0
        self.weights = [w - self.lr * g * scale for w, g in zip(self.weights, grads)]
        self.losses.append(loss)
        return True

    def mean_loss(self):
        return sum(self.losses) / len(self.losses) if self.losses else None
'''})

add(id="fix-release", cat="不具合の修正", level=2,
    prompt="""録音中にほかのアプリを消音する常駐ツール muter.py が、しばらく動かすと落ちます。原因を直してください。
期待する動作:
- Session.release() は何度呼んでも、api.release(handle) は1回だけ呼ぶ。解放後の get_mute / set_mute は RuntimeError にし、api は呼ばない。
- Muter.mute_others(): exclude 以外の全セッションを消音し、消音前の状態を覚える。すでに消音中なら(2回目の呼び出しなら)何もしない。
- Muter.restore(): 覚えた状態に戻す。もとから消音だったものは消音のまま。消音していないときに呼んでも何もしない。
- どちらも、1つのセッションが例外 OSError を出しても残りは処理する。開いたセッションは、例外があっても必ず解放する。
- restore のあと、また mute_others から使える。
api の関数は open_sessions() -> [(アプリ名, handle)], get_mute(handle), set_mute(handle, bool), release(handle) です。""",
    files={"muter.py": '''class Session:
    def __init__(self, api, name, handle):
        self.api, self.name, self.handle = api, name, handle

    def get_mute(self):
        return self.api.get_mute(self.handle)

    def set_mute(self, value):
        self.api.set_mute(self.handle, value)

    def release(self):
        self.api.release(self.handle)

    def __del__(self):
        self.release()


class Muter:
    def __init__(self, api, exclude=()):
        self.api, self.exclude, self.saved = api, exclude, {}

    def _sessions(self):
        return [Session(self.api, n, h) for n, h in self.api.open_sessions()]

    def mute_others(self):
        for s in self._sessions():
            if s.name in self.exclude:
                continue
            self.saved[s.name] = s.get_mute()
            s.set_mute(True)
            s.release()

    def restore(self):
        for s in self._sessions():
            s.set_mute(self.saved[s.name])
            s.release()
'''},
    test=PY_HEAD + '''import gc
from muter import Session, Muter
class Api:
    def __init__(self, state, bad=()): self.state, self.bad, self.live, self.n, self.rel = dict(state), set(bad), {}, 0, 0
    def open_sessions(self):
        out = []
        for name in self.state: self.n += 1; self.live[self.n] = name; out.append((name, self.n))
        return out
    def _g(self, h):
        assert h in self.live, "解放済みのハンドルを使った"
        if self.live[h] in self.bad: raise OSError("device")
        return self.live[h]
    def get_mute(self, h): return self.state[self._g(h)]
    def set_mute(self, h, v): self.state[self._g(h)] = v
    def release(self, h):
        assert h in self.live, "同じハンドルを2回解放した"
        del self.live[h]; self.rel += 1
a = Api({"x": False}); (n, h), = a.open_sessions(); s = Session(a, n, h); s.release(); s.release()
for f in (s.get_mute, lambda: s.set_mute(True)):
    try: f()
    except RuntimeError: pass
    else: raise AssertionError("解放後の操作が RuntimeError にならない")
del s; gc.collect(); assert a.rel == 1, f"release の回数 {a.rel}"
a = Api({"rec": False, "music": False, "chat": True, "game": False}); m = Muter(a, exclude=("rec",))
m.restore(); assert a.state["chat"] is True and a.state["music"] is False, "消音前の restore で状態が変わった"
for _ in range(3):
    m.mute_others(); m.mute_others()
    assert a.state == {"rec": False, "music": True, "chat": True, "game": True}, f"消音後 {a.state}"
    a.state["new"] = False
    m.restore(); assert a.state == {"rec": False, "music": False, "chat": True, "game": False, "new": False}, f"復元後 {a.state}"
    del a.state["new"]; m.restore()
gc.collect(); assert not a.live, f"解放漏れ {a.live}"
a = Api({"bad": False, "music": False}, bad=["bad"]); m = Muter(a); m.mute_others(); assert a.state["music"] is True, "例外のあと残りを消音していない"
m.restore(); assert a.state["music"] is False, "例外のあと残りを戻していない"; gc.collect(); assert not a.live, "例外時の解放漏れ"
print("ALL_OK")
''',
    solution={"muter.py": '''class Session:
    def __init__(self, api, name, handle):
        self.api, self.name, self.handle, self.open = api, name, handle, True

    def _check(self):
        if not self.open:
            raise RuntimeError("released")

    def get_mute(self):
        self._check()
        return self.api.get_mute(self.handle)

    def set_mute(self, value):
        self._check()
        self.api.set_mute(self.handle, value)

    def release(self):
        if self.open:
            self.open = False
            self.api.release(self.handle)


class Muter:
    def __init__(self, api, exclude=()):
        self.api, self.exclude, self.saved = api, exclude, None

    def _each(self, fn):
        for s in [Session(self.api, n, h) for n, h in self.api.open_sessions()]:
            try:
                fn(s)
            except OSError:
                pass
            finally:
                s.release()

    def mute_others(self):
        if self.saved is not None:
            return
        self.saved = {}

        def fn(s):
            if s.name not in self.exclude:
                old = s.get_mute()
                s.set_mute(True)
                self.saved[s.name] = old
        self._each(fn)

    def restore(self):
        if self.saved is None:
            return
        saved, self.saved = self.saved, None

        def fn(s):
            if s.name in saved:
                s.set_mute(saved[s.name])
        self._each(fn)
'''})

add(id="fix-poller", cat="不具合の修正", level=3, lang="js",
    prompt="""poller.mjs は利用量を定期取得する部品です。取得が重なる、止めても動き続ける、429 のあと間隔が戻らない、という不具合があります。直してください。
期待する動作:
- start() はすぐに1回取得し、取得が終わってから次を予約する。取得が同時に2つ走ることはない。動作中の start() は何もしない。
- 成功したら onData(結果) を呼び、次は intervalMs 後。
- error.status が 429 のときは待ち時間を直前の2倍にする(初回は intervalMs の2倍)。上限は maxBackoffMs。成功したら intervalMs に戻す。
- 429 以外のエラーでは待ち時間を変えず(直前の待ち時間のまま)、次を予約する。エラーで外へ例外を漏らさない。
- stop() のあとは予約を取り消し、取得中だった結果が届いても onData を呼ばず、次も予約しない。
- stop() の直後に start() したら、すぐ新しい取得を始め、待ち時間は intervalMs に戻す。古い取得の結果は捨て、予約にも影響させない。
- onData が例外を投げても、次の予約は続ける。その場合も取得は成功として扱う。
コンストラクタの引数と、予約に setTimer / clearTimer を使う点は変えないでください。""",
    files={"poller.mjs": '''export class UsagePoller {
  constructor({ fetchUsage, onData, intervalMs, maxBackoffMs, setTimer = setTimeout, clearTimer = clearTimeout }) {
    Object.assign(this, { fetchUsage, onData, intervalMs, maxBackoffMs, setTimer, clearTimer });
    this.delay = intervalMs;
    this.timer = null;
  }

  start() {
    this.poll();
  }

  stop() {
    this.clearTimer(this.timer);
  }

  async poll() {
    this.timer = this.setTimer(() => this.poll(), this.delay);
    try {
      const data = await this.fetchUsage();
      this.onData(data);
    } catch (error) {
      if (error.status === 429) {
        this.delay = this.delay * 2;
      }
    }
  }
}
'''},
    test='''import assert from "node:assert/strict";
import { UsagePoller } from "/w/poller.mjs";
process.on("unhandledRejection", (e) => { console.error("例外が漏れた", e); process.exit(1); });
const tick = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
function rig(extra = {}) {
  const r = { timers: new Map(), id: 0, calls: [], data: [], active: 0 };
  r.p = new UsagePoller({
    intervalMs: 100, maxBackoffMs: 500, onData: (d) => r.data.push(d),
    fetchUsage: () => new Promise((ok, ng) => r.calls.push({ ok, ng })),
    setTimer: (f, ms) => { r.timers.set(++r.id, { f, ms }); return r.id; },
    clearTimer: (id) => { r.timers.delete(id); }, ...extra });
  r.fire = async () => { assert.equal(r.timers.size, 1, `予約は1つのはず(実際 ${r.timers.size})`); const [[id, t]] = r.timers; r.timers.delete(id); t.f(); await tick(); return t.ms; };
  r.ok = async (i, v) => { r.calls[i].ok(v); await tick(); };
  r.ng = async (i, status) => { r.calls[i].ng(Object.assign(new Error("x"), { status })); await tick(); };
  return r;
}
let r = rig(); r.p.start(); await tick(); r.p.start(); await tick();
assert.equal(r.calls.length, 1, "start 2回で取得が重なった"); assert.equal(r.timers.size, 0, "取得が終わる前に次を予約した");
await r.ok(0, "a"); assert.deepEqual(r.data, ["a"]); assert.equal(await r.fire(), 100, "成功後の間隔");
await r.ng(1, 429); assert.equal(await r.fire(), 200, "429 1回目"); await r.ng(2, 429); assert.equal(await r.fire(), 400, "429 2回目");
await r.ng(3, 500); assert.equal(await r.fire(), 400, "500 では間隔を変えない"); await r.ng(4, 429); assert.equal(await r.fire(), 500, "上限");
await r.ok(5, "b"); assert.equal(await r.fire(), 100, "成功で間隔を戻す");
r.p.stop(); await r.ok(6, "late"); assert.deepEqual(r.data, ["a", "b"], "stop 後に onData を呼んだ"); assert.equal(r.timers.size, 0, "stop 後に予約した");
r = rig(); r.p.start(); await tick(); await r.ng(0, 429); r.p.stop(); assert.equal(r.timers.size, 0, "stop で予約が残った");
r.p.start(); await tick(); assert.equal(r.calls.length, 2, "再開ですぐ取得しない"); r.p.stop(); r.p.start(); await tick(); assert.equal(r.calls.length, 3, "取得中に止めて再開したとき、すぐ取得しない");
await r.ok(1, "old"); assert.deepEqual(r.data, [], "古い取得の結果を使った"); assert.equal(r.timers.size, 0, "古い取得が予約した");
r.p.start(); await tick(); assert.equal(r.calls.length, 3, "古い取得の完了で動作中の印が消えた");
await r.ok(2, "new"); assert.deepEqual(r.data, ["new"]); assert.equal(await r.fire(), 100, "再開後の間隔");
r = rig({ onData: () => { throw new Error("ui"); } }); r.p.start(); await tick(); await r.ng(0, 429); await r.fire(); await r.ok(1, "a"); assert.equal(await r.fire(), 100, "onData の例外後");
r = rig({ fetchUsage: () => { throw Object.assign(new Error("sync"), { status: 429 }); } }); r.p.start(); await tick(); assert.equal([...r.timers.values()][0]?.ms, 200, "同期的な例外");
console.log("ALL_OK");
''',
    solution={"poller.mjs": '''export class UsagePoller {
  constructor({ fetchUsage, onData, intervalMs, maxBackoffMs, setTimer = setTimeout, clearTimer = clearTimeout }) {
    Object.assign(this, { fetchUsage, onData, intervalMs, maxBackoffMs, setTimer, clearTimer });
    this.delay = intervalMs;
    this.timer = null;
    this.run = null;
  }

  start() {
    if (this.run) return;
    this.run = {};
    this.delay = this.intervalMs;
    this.poll(this.run);
  }

  stop() {
    this.run = null;
    if (this.timer !== null) this.clearTimer(this.timer);
    this.timer = null;
  }

  async poll(run) {
    let data, ok = false;
    try {
      data = await this.fetchUsage();
      ok = true;
    } catch (error) {
      if (this.run === run && error?.status === 429) this.delay = Math.min(this.delay * 2, this.maxBackoffMs);
    }
    if (this.run !== run) return;
    if (ok) {
      this.delay = this.intervalMs;
      try { this.onData(data); } catch {}
      if (this.run !== run) return;
    }
    this.timer = this.setTimer(() => { this.timer = null; this.poll(run); }, this.delay);
  }
}
'''})

add(id="fix-daily", cat="不具合の修正", level=3,
    prompt="""作業時間の集計が、日付をまたぐ作業や海外からの記録でずれます。events.py と report.py を直してください。
入力は {"id", "user", "type": "start" か "stop", "at": ISO 8601 の時刻(オフセットつき。末尾 Z もある)} のリストです。
期待する動作:
- daily_minutes(events) は {ユーザー: {"YYYY-MM-DD": 分(整数)}} を返す。日付は日本時間で区切る。
- 入力の順番は不定。時刻の順に処理する。同じ id の記録は、渡されたリストで先に出てくる1件だけを使う(時刻の早さは関係ない)。
- start から次の stop までを作業時間とする。start が続いたら、後の start は無視する。start のない stop は無視する。stop のない start も無視する。
- 日本時間の0時をまたぐ作業は、日ごとに分ける(2日以上またぐこともある)。
- 秒の端数は、ユーザーと日ごとに合計してから、分に切り捨てる。0分の日は載せない。記録が1日もないユーザーも載せない。
- 渡されたリストや辞書は書き換えない。""",
    files={"events.py": '''from datetime import datetime


def parse(event):
    event["at"] = datetime.fromisoformat(event["at"].replace("Z", ""))
    return event


def clean(events):
    seen, out = [], []
    for e in map(parse, events):
        if e["id"] in seen:
            continue
        out.append(e)
    return out
''', "report.py": '''from collections import defaultdict

from events import clean


def daily_minutes(events):
    total, open_ = defaultdict(dict), {}
    for e in clean(events):
        if e["type"] == "start":
            open_[e["user"]] = e["at"]
        else:
            start = open_[e["user"]]
            day = start.date().isoformat()
            minutes = (e["at"] - start).seconds // 60
            total[e["user"]][day] = total[e["user"]].get(day, 0) + minutes
    return total
'''},
    test=PY_HEAD + '''import copy
from report import daily_minutes
def ev(i, u, t, at): return {"id": i, "user": u, "type": t, "at": at}
def eq(evs, want, m):
    keep = copy.deepcopy(evs); got = daily_minutes(evs); got = {k: dict(v) for k, v in got.items()}
    assert got == want, f"{m}: 期待 {want} / 実際 {got}"
    assert evs == keep, f"{m}: 入力を書き換えている"
J = "+09:00"
eq([ev(1, "a", "start", "2026-05-01T09:00:00"+J), ev(2, "a", "stop", "2026-05-01T10:30:00"+J)], {"a": {"2026-05-01": 90}}, "基本")
eq([ev(1, "a", "start", "2026-05-01T16:00:00Z"), ev(2, "a", "stop", "2026-05-01T17:00:00Z")], {"a": {"2026-05-02": 60}}, "UTC の記録")
eq([ev(1, "a", "start", "2026-05-01T10:00:00-04:00"), ev(2, "a", "stop", "2026-05-02T01:00:00"+J)], {"a": {"2026-05-01": 60, "2026-05-02": 60}}, "オフセットの混在と日またぎ")
eq([ev(1, "a", "start", "2026-05-01T23:00:00"+J), ev(2, "a", "stop", "2026-05-04T01:00:00"+J)], {"a": {"2026-05-01": 60, "2026-05-02": 1440, "2026-05-03": 1440, "2026-05-04": 60}}, "3回またぐ")
eq([ev(2, "a", "stop", "2026-05-01T10:00:00"+J), ev(1, "a", "start", "2026-05-01T09:00:00"+J)], {"a": {"2026-05-01": 60}}, "順番の入れ替わり")
eq([ev(1, "a", "start", "2026-05-01T09:00:00"+J), ev(1, "a", "start", "2026-05-01T08:00:00"+J), ev(2, "a", "stop", "2026-05-01T10:00:00"+J), ev(2, "a", "stop", "2026-05-01T12:00:00"+J)], {"a": {"2026-05-01": 60}}, "id の重複(入力で最初の1件)")
eq([ev(0, "a", "stop", "2026-05-01T08:00:00"+J), ev(1, "a", "start", "2026-05-01T09:00:00"+J), ev(2, "a", "start", "2026-05-01T09:30:00"+J), ev(3, "a", "stop", "2026-05-01T10:00:00"+J), ev(4, "a", "stop", "2026-05-01T11:00:00"+J), ev(5, "a", "start", "2026-05-01T12:00:00"+J), ev(6, "b", "start", "2026-05-01T12:00:00"+J)], {"a": {"2026-05-01": 60}}, "対にならない記録")
eq([ev(1, "a", "start", "2026-05-01T09:00:00"+J), ev(2, "a", "stop", "2026-05-01T09:00:40"+J), ev(3, "a", "start", "2026-05-01T10:00:00"+J), ev(4, "a", "stop", "2026-05-01T10:00:40"+J), ev(5, "c", "start", "2026-05-01T10:00:00"+J), ev(6, "c", "stop", "2026-05-01T10:00:59"+J)], {"a": {"2026-05-01": 1}}, "秒の端数")
eq([], {}, "空")
print("ALL_OK")
''',
    solution={"events.py": '''from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))


def clean(events):
    seen, out = set(), []
    for e in events:
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        out.append({**e, "at": datetime.fromisoformat(e["at"].replace("Z", "+00:00")).astimezone(JST)})
    return sorted(out, key=lambda e: e["at"])
''', "report.py": '''from collections import defaultdict
from datetime import datetime, time, timedelta

from events import JST, clean


def daily_minutes(events):
    total, open_ = defaultdict(lambda: defaultdict(float)), {}
    for e in clean(events):
        u = e["user"]
        if e["type"] == "start":
            open_.setdefault(u, e["at"])
        elif u in open_:
            cur = open_.pop(u)
            while cur < e["at"]:
                nxt = min(e["at"], datetime.combine(cur.date() + timedelta(days=1), time(), JST))
                total[u][cur.date().isoformat()] += (nxt - cur).total_seconds()
                cur = nxt
    out = {u: {d: int(s // 60) for d, s in days.items() if s >= 60} for u, days in total.items()}
    return {u: d for u, d in out.items() if d}
'''})

add(id="add-csv", cat="機能の追加", level=1,
    prompt="""tool.py は購入記録(JSON)を表示する小さなコマンドです。--format に csv を足してください。
- 1行目は見出し date,item,price。区切りや引用符、改行を含む値は、CSV の規則どおりに囲む。行の終わりは \\n。
- --output FILE も足す。指定したら画面に出さずに、UTF-8 でそのファイルへ書く(全部の形式で使える)。
- 既存の text と json の出力は変えない。""",
    files={"tool.py": '''import argparse
import json


def render(rows, fmt):
    if fmt == "json":
        return json.dumps(rows, ensure_ascii=False) + "\\n"
    return "".join(f"{r['date']} {r['item']} {r['price']}円\\n" for r in rows)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("path")
    p.add_argument("--format", choices=["text", "json"], default="text")
    a = p.parse_args(argv)
    with open(a.path, encoding="utf-8") as f:
        rows = json.load(f)
    print(render(rows, a.format), end="")


if __name__ == "__main__":
    main()
'''},
    test=PY_HEAD + '''import subprocess, csv, io, os
rows = [{"date": "2026-01-02", "item": "りんご", "price": 120}, {"date": "2026-01-03", "item": '本, "上巻"', "price": 900}, {"date": "2026-01-04", "item": "二行\\nの品", "price": 5}]
open("/tmp/a.json", "w", encoding="utf-8").write(json.dumps(rows))
env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
def run(*a):
    r = subprocess.run([sys.executable, "/w/tool.py", "/tmp/a.json", *a], capture_output=True, env=env); assert r.returncode == 0, r.stderr.decode()[-600:]; return r.stdout.decode()
want = 'date,item,price\\n2026-01-02,りんご,120\\n2026-01-03,"本, ""上巻""",900\\n2026-01-04,"二行\\nの品",5\\n'
got = run("--format", "csv"); assert got == want, f"csv の出力: 期待 {want!r} / 実際 {got!r}"
assert run() == "2026-01-02 りんご 120円\\n2026-01-03 本, \\"上巻\\" 900円\\n2026-01-04 二行\\nの品 5円\\n", "text が変わった"
assert json.loads(run("--format", "json")) == rows, "json が変わった"
for f, w in (("csv", want), ("text", run())):
    assert run("--format", f, "--output", "/tmp/o") == "", "--output でも画面に出ている"
    b = open("/tmp/o", "rb").read(); assert b == w.encode("utf-8"), f"{f} のファイル: 期待 {w.encode()!r} / 実際 {b!r}"
print("ALL_OK")
''',
    solution={"tool.py": '''import argparse
import csv
import io
import json


def render(rows, fmt):
    if fmt == "json":
        return json.dumps(rows, ensure_ascii=False) + "\\n"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\\n")
        w.writerow(["date", "item", "price"])
        w.writerows([r["date"], r["item"], r["price"]] for r in rows)
        return buf.getvalue()
    return "".join(f"{r['date']} {r['item']} {r['price']}円\\n" for r in rows)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("path")
    p.add_argument("--format", choices=["text", "json", "csv"], default="text")
    p.add_argument("--output")
    a = p.parse_args(argv)
    with open(a.path, encoding="utf-8") as f:
        rows = json.load(f)
    text = render(rows, a.format)
    if a.output:
        with open(a.output, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
'''})

add(id="add-undo", cat="機能の追加", level=2, lang="js",
    prompt="""store.mjs は作業リストの状態を持つ部品です。元に戻す・やり直しを足してください。
- undo() と redo() は、できたら true、できなければ false を返す。canUndo / canRedo を getter で用意する。
- add / remove / toggle / rename がそれぞれ1回分。状態が変わらない操作(存在しない id、同じ名前への rename)は履歴に入れず、通知もしない。
- 新しい操作をしたら、やり直しの履歴は消す。履歴は直近50回分まで。
- undo / redo で状態が変わったときも、subscribe した関数に items を渡して1回通知する。
- items は外から書き換えられても、中の状態や履歴に影響しないようにする。通知で渡す値も同じ。
- undo のあとに add しても、id は過去に使ったものと重ならない。
今あるメソッドの使い方は変えないでください。""",
    files={"store.mjs": '''export class Store {
  #items = [];
  #nextId = 1;
  #listeners = new Set();

  get items() {
    return this.#items;
  }

  subscribe(fn) {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  #emit() {
    for (const fn of this.#listeners) fn(this.#items);
  }

  add(title) {
    const item = { id: this.#nextId++, title, done: false };
    this.#items.push(item);
    this.#emit();
    return item.id;
  }

  remove(id) {
    this.#items = this.#items.filter((i) => i.id !== id);
    this.#emit();
  }

  toggle(id) {
    const item = this.#items.find((i) => i.id === id);
    if (item) item.done = !item.done;
    this.#emit();
  }

  rename(id, title) {
    const item = this.#items.find((i) => i.id === id);
    if (item) item.title = title;
    this.#emit();
  }
}
'''},
    test='''import assert from "node:assert/strict";
import { Store } from "/w/store.mjs";
const names = (s) => s.items.map((i) => i.title + (i.done ? "*" : "")).join(",");
let s = new Store(), n = 0, last; const off = s.subscribe((x) => { n++; last = x; });
assert.equal(s.canUndo, false); assert.equal(s.undo(), false); assert.equal(s.redo(), false); assert.equal(n, 0, "できない undo で通知した");
const a = s.add("a"), b = s.add("b"); s.toggle(a); s.rename(b, "B"); s.remove(a); assert.equal(names(s), "B"); assert.equal(n, 5);
s.remove(99); s.toggle(99); s.rename(99, "x"); s.rename(b, "B"); assert.equal(n, 5, "変わらない操作で通知した");
assert.equal(s.undo(), true); assert.equal(names(s), "a*,B", "remove の取り消し"); assert.equal(n, 6, "undo の通知"); assert.equal(last.length, 2);
s.undo(); assert.equal(names(s), "a*,b"); s.undo(); assert.equal(names(s), "a,b", "toggle の取り消し"); assert.equal(s.canRedo, true);
s.redo(); s.redo(); assert.equal(names(s), "a*,B", "redo"); s.undo();
const c = s.add("c"); assert.ok(c > b, "id が重なった"); assert.equal(s.canRedo, false, "新しい操作でやり直しが残った"); assert.equal(s.redo(), false);
s.undo(); const d = s.add("d"); assert.ok(d !== c, "undo 後の add で id が重なった");
try { s.items[0].title = "HACK"; s.items.push({}); last[0].title = "HACK"; } catch {}
assert.equal(names(s), "a*,b,d", "外から状態を書き換えられた"); s.undo(); assert.equal(names(s), "a*,b", "履歴を書き換えられた");
off(); const k = n; s.add("z"); assert.equal(n, k, "解除後に通知した");
s = new Store(); for (let i = 0; i < 60; i++) s.add("t" + i); let u = 0; while (s.undo()) u++; assert.equal(u, 50, "履歴の上限"); assert.equal(s.items.length, 10); u = 0; while (s.redo()) u++; assert.equal(u, 50, "やり直しの回数");
console.log("ALL_OK");
''',
    solution={"store.mjs": '''const copy = (items) => items.map((i) => ({ ...i }));

export class Store {
  #items = [];
  #nextId = 1;
  #listeners = new Set();
  #undo = [];
  #redo = [];

  get items() { return copy(this.#items); }
  get canUndo() { return this.#undo.length > 0; }
  get canRedo() { return this.#redo.length > 0; }

  subscribe(fn) {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  #emit() {
    for (const fn of this.#listeners) fn(this.items);
  }

  #apply(next) {
    this.#undo.push(this.#items);
    if (this.#undo.length > 50) this.#undo.shift();
    this.#redo = [];
    this.#items = next;
    this.#emit();
  }

  #move(from, to) {
    if (!from.length) return false;
    to.push(this.#items);
    this.#items = from.pop();
    this.#emit();
    return true;
  }

  undo() { return this.#move(this.#undo, this.#redo); }
  redo() { return this.#move(this.#redo, this.#undo); }

  add(title) {
    const id = this.#nextId++;
    this.#apply([...this.#items, { id, title, done: false }]);
    return id;
  }

  remove(id) {
    if (this.#items.some((i) => i.id === id)) this.#apply(this.#items.filter((i) => i.id !== id));
  }

  #change(id, fn) {
    this.#apply(this.#items.map((i) => (i.id === id ? { ...i, ...fn(i) } : i)));
  }

  toggle(id) {
    if (this.#items.some((i) => i.id === id)) this.#change(id, (i) => ({ done: !i.done }));
  }

  rename(id, title) {
    if (this.#items.some((i) => i.id === id && i.title !== title)) this.#change(id, () => ({ title }));
  }
}
'''})

add(id="add-subtitles", cat="機能の追加", level=2,
    prompt="""srt.py は字幕ファイル(SRT)を読み書きします。edit.py を新しく作り、次の2つを実装してください。parse と format は srt.py のものを使います。
- shift(cues, ms): 全体を ms ミリ秒ずらした新しいリストを返す(負も可)。開始が負になるなら 0 にする。終了が 0 以下になる字幕は取り除く。
- merge_short(cues, min_ms, max_chars): 先頭から順に見て、表示時間が min_ms 未満の字幕を、次の字幕とつなぐ。
  つないだ本文は、改行を入れずに連結する。つなぐと max_chars 文字を超えるなら、つながない。
  つないだ結果がまだ min_ms 未満なら、さらに次ともつなぐ。最後の字幕が短くても、前とはつながない。
  つないだ字幕の開始は最初のもの、終了は最後のもの。
どちらも元の cues は書き換えません。
srt.py にも不具合が1つあります。Windows の改行(\\r\\n)のファイルを読むと字幕が1つにまとまってしまうので、直してください。""",
    files={"srt.py": '''import re
from dataclasses import dataclass


@dataclass
class Cue:
    start: int   # ミリ秒
    end: int
    text: str


def _ms(s):
    h, m, sec, ms = map(int, re.split("[:,]", s.strip()))
    return ((h * 60 + m) * 60 + sec) * 1000 + ms


def _time(ms):
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def parse(text):
    cues = []
    for block in text.strip().split("\\n\\n"):
        lines = block.split("\\n")
        if len(lines) < 2:
            continue
        start, end = lines[1].split("-->")
        cues.append(Cue(_ms(start), _ms(end), "\\n".join(lines[2:])))
    return cues


def format(cues):
    return "\\n".join(f"{i}\\n{_time(c.start)} --> {_time(c.end)}\\n{c.text}\\n" for i, c in enumerate(cues, 1))
'''},
    test=PY_HEAD + '''import copy
from srt import parse, format, Cue
from edit import shift, merge_short
t = "1\\n00:00:01,000 --> 00:00:02,500\\nこんにちは\\n\\n2\\n01:02:03,004 --> 01:02:05,000\\n二行\\nです\\n"
c = parse(t); assert c == [Cue(1000, 2500, "こんにちは"), Cue(3723004, 3725000, "二行\\nです")], f"parse {c}"
assert format(c) == t, "format が変わった"; w = parse(t.replace("\\n", "\\r\\n")); assert w == c, f"\\\\r\\\\n の読み込み {w}"
def T(l): return [(x.start, x.end, x.text) for x in l]
x = [Cue(0, 500, "a"), Cue(600, 1500, "b"), Cue(2000, 3000, "c")]; k = copy.deepcopy(x)
assert T(shift(x, 250)) == [(250, 750, "a"), (850, 1750, "b"), (2250, 3250, "c")]; assert x == k, "shift が元を書き換えた"
assert T(shift(x, -500)) == [(100, 1000, "b"), (1500, 2500, "c")], f"終了0の除去 {T(shift(x, -500))}"
assert T(shift(x, -1000)) == [(0, 500, "b"), (1000, 2000, "c")], f"開始の切り詰め {T(shift(x, -1000))}"
assert T(merge_short(x, 600, 10)) == [(0, 1500, "ab"), (2000, 3000, "c")], f"merge {T(merge_short(x, 600, 10))}"; assert x == k, "merge_short が元を書き換えた"
assert T(merge_short(x, 600, 1)) == T(x), "文字数の上限"
y = [Cue(0, 100, "あ"), Cue(100, 200, "い"), Cue(200, 300, "う"), Cue(300, 1400, "え"), Cue(1500, 1600, "お")]
assert T(merge_short(y, 1000, 10)) == [(0, 1400, "あいうえ"), (1500, 1600, "お")], f"連続 {T(merge_short(y, 1000, 10))}"
assert T(merge_short(y, 1000, 2)) == [(0, 200, "あい"), (200, 1400, "うえ"), (1500, 1600, "お")], f"上限2 {T(merge_short(y, 1000, 2))}"
assert T(merge_short(y, 100, 10)) == T(y), "min_ms ちょうどは短くない"; assert merge_short([], 1, 1) == []
print("ALL_OK")
''',
    solution={"edit.py": '''from dataclasses import replace


def shift(cues, ms):
    return [replace(c, start=max(0, c.start + ms), end=c.end + ms) for c in cues if c.end + ms > 0]


def merge_short(cues, min_ms, max_chars):
    out, i = [], 0
    while i < len(cues):
        cur = replace(cues[i])
        i += 1
        while i < len(cues) and cur.end - cur.start < min_ms and len(cur.text + cues[i].text) <= max_chars:
            cur = replace(cur, end=cues[i].end, text=cur.text + cues[i].text)
            i += 1
        out.append(cur)
    return out
''', "srt.py": '''import re
from dataclasses import dataclass


@dataclass
class Cue:
    start: int   # ミリ秒
    end: int
    text: str


def _ms(s):
    h, m, sec, ms = map(int, re.split("[:,]", s.strip()))
    return ((h * 60 + m) * 60 + sec) * 1000 + ms


def _time(ms):
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def parse(text):
    cues = []
    for block in text.replace("\\r\\n", "\\n").strip().split("\\n\\n"):
        lines = block.split("\\n")
        if len(lines) < 2:
            continue
        start, end = lines[1].split("-->")
        cues.append(Cue(_ms(start), _ms(end), "\\n".join(lines[2:])))
    return cues


def format(cues):
    return "\\n".join(f"{i}\\n{_time(c.start)} --> {_time(c.end)}\\n{c.text}\\n" for i, c in enumerate(cues, 1))
'''})

add(id="add-jobs", cat="機能の追加", level=3,
    prompt="""動画制作の工程を順番に動かす jobs.py を完成させてください。今は書かれた順に動かすだけです。
Job(name, fn, needs=(), retries=0) のリストを run_all(jobs, state_path=None) に渡します。
- needs の工程が全部成功してから動かす。動かせる工程が複数あれば、リストの順。
- fn は、needs の結果を {名前: 結果} で受け取り、JSON にできる値を返す。
- 例外が出たら retries 回までやり直す。それでも失敗なら "failed"。それに(間接的にも)依存する工程は動かさず "skipped"。無関係の工程は続ける。
- 戻り値は {名前: {"status": "done" / "failed" / "skipped", "result": 結果か None, "attempts": 今回動かした回数}}。リストの順に並べる。
- 名前の重複、存在しない needs、循環は、何も動かす前に ValueError。循環のメッセージには、循環に含まれる工程名を入れる。
- state_path があれば、成功するたびに結果を保存する。次に同じファイルで呼ぶと、成功済みの工程は動かさず、保存した結果を使う(attempts は 0)。
  ただし、needs のどれかを今回動かし直したら、その工程も動かし直す。
- 状態ファイルが壊れていたら、ないものとして扱う。保存の途中で落ちても、前の状態ファイルは壊れないようにする。""",
    files={"jobs.py": '''from dataclasses import dataclass
from typing import Callable


@dataclass
class Job:
    name: str
    fn: Callable
    needs: tuple = ()
    retries: int = 0


def run_all(jobs, state_path=None):
    out = {}
    for job in jobs:
        out[job.name] = {"status": "done", "result": job.fn({}), "attempts": 1}
    return out
'''},
    test=PY_HEAD + '''import os
from jobs import Job, run_all
log = []
def mk(name, value=None, fail=0):
    n = [0]
    def fn(inputs):
        log.append(name); n[0] += 1
        if n[0] <= fail: raise RuntimeError(name)
        return value if value is not None else {"in": inputs}
    return fn
def eq(a, b, m): assert a == b, f"{m}: 期待 {b!r} / 実際 {a!r}"
r = run_all([Job("mix", mk("mix"), ("voice", "bgm")), Job("voice", mk("voice", 1)), Job("bgm", mk("bgm", 2)), Job("solo", mk("solo", 3))])
eq(log, ["voice", "bgm", "mix", "solo"], "順番"); eq(list(r), ["mix", "voice", "bgm", "solo"], "戻り値の順"); eq(r["mix"], {"status": "done", "result": {"in": {"voice": 1, "bgm": 2}}, "attempts": 1}, "入力")
log.clear(); r = run_all([Job("a", mk("a", 1, fail=2), retries=2), Job("b", mk("b", 1, fail=9), retries=1), Job("c", mk("c"), ("b",)), Job("d", mk("d"), ("c", "a")), Job("e", mk("e", 5), ("a",))])
eq({k: (v["status"], v["attempts"]) for k, v in r.items()}, {"a": ("done", 3), "b": ("failed", 2), "c": ("skipped", 0), "d": ("skipped", 0), "e": ("done", 1)}, "失敗とやり直し"); eq(r["b"]["result"], None, "失敗の結果")
log.clear()
for jobs, words in (([Job("a", mk("a")), Job("a", mk("a"))], ()), ([Job("ok", mk("ok")), Job("a", mk("a"), ("zz",))], ()), ([Job("ok", mk("ok")), Job("x1", mk("x"), ("y1",)), Job("y1", mk("y"), ("x1",))], ("x1", "y1")), ([Job("s", mk("s"), ("s",))], ("s",))):
    try: run_all(jobs)
    except ValueError as e: assert all(w in str(e) for w in words), f"循環のメッセージに工程名がない: {e}"
    else: raise AssertionError("ValueError にならない")
eq(log, [], "検査の前に動かした")
p = "/tmp/state.json"; bad = [True]
def flaky(i):
    log.append("up")
    if bad[0]: raise RuntimeError
    return i["cut"] + 1
def jobs(): return [Job("cut", mk("cut", 10)), Job("up", flaky, ("cut",)), Job("post", mk("post"), ("up",))]
r = run_all(jobs(), p); eq([v["status"] for v in r.values()], ["done", "failed", "skipped"], "1回目"); bad[0] = False; log.clear()
r = run_all(jobs(), p); eq(log, ["up", "post"], "再開"); eq(r["cut"], {"status": "done", "result": 10, "attempts": 0}, "保存した結果"); eq(r["post"]["result"], {"in": {"up": 11}}, "再開後の入力"); log.clear()
r = run_all(jobs(), p); eq(log, [], "全部済み"); eq([v["attempts"] for v in r.values()], [0, 0, 0], "attempts")
j = jobs(); j[0] = Job("cut2", mk("cut2", 20)); j[1] = Job("up", lambda i: (log.append("up"), i["cut2"])[1], ("cut2",)); r = run_all(j, p); eq(log, ["cut2", "up", "post"], "needs を動かし直したら下流も動かす"); log.clear()
open(p, "w").write("{broken"); r = run_all(jobs(), p); eq(log, ["cut", "up", "post"], "壊れた状態ファイル")
os.makedirs("/tmp/s", exist_ok=True); q = "/tmp/s/st.json"; run_all([Job("a", mk("a", 1))], q); before = open(q).read()
real = json.dump, json.dumps
def boom(*a, **k): raise OSError("disk full")
import builtins, io, json; ro = builtins.open
class Half:
    def __init__(s, f): s.f = f
    def write(s, x): s.f.write(x[:3]); s.f.flush(); raise OSError("disk full")
    def __enter__(s): return s
    def __exit__(s, *a): s.f.close()
    def __getattr__(s, n): return getattr(s.f, n)
def fake(f, mode="r", *a, **k):
    h = ro(f, mode, *a, **k); return Half(h) if any(c in mode for c in "wax+") and (isinstance(f, int) or str(f).startswith("/tmp/s")) else h
builtins.open = io.open = fake
try: run_all([Job("a", mk("a", 1)), Job("b", mk("b", 2))], q)
except OSError: pass
finally: builtins.open = io.open = ro
now = open(q).read()
if now != before:
    try: json.loads(now)
    except ValueError: raise AssertionError(f"保存に失敗したとき、前の状態ファイルが壊れた: {now!r}")
log.clear(); r = run_all([Job("a", mk("a", 1))], q); eq((log, r["a"]["result"]), ([], 1), "保存に失敗したあとの再開")
print("ALL_OK")
''',
    solution={"jobs.py": '''import json
import os
from dataclasses import dataclass
from typing import Callable


@dataclass
class Job:
    name: str
    fn: Callable
    needs: tuple = ()
    retries: int = 0


def _check(jobs):
    by = {j.name: j for j in jobs}
    if len(by) != len(jobs):
        raise ValueError("名前が重複しています")
    for j in jobs:
        for n in j.needs:
            if n not in by:
                raise ValueError(f"{j.name} の needs に {n} がありません")
    done = set()
    while True:
        ready = [j.name for j in jobs if j.name not in done and all(n in done for n in j.needs)]
        if not ready:
            break
        done.update(ready)
    rest = [j.name for j in jobs if j.name not in done]
    if rest:
        raise ValueError("循環しています: " + ", ".join(rest))


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path, state):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(state, ensure_ascii=False))
    os.replace(tmp, path)


def run_all(jobs, state_path=None):
    _check(jobs)
    state = _load(state_path) if state_path else {}
    out = {}
    while len(out) < len(jobs):
        job = next(j for j in jobs if j.name not in out and all(n in out for n in j.needs))
        if any(out[n]["status"] != "done" for n in job.needs):
            out[job.name] = {"status": "skipped", "result": None, "attempts": 0}
            continue
        if job.name in state and not any(out[n]["attempts"] for n in job.needs):
            out[job.name] = {"status": "done", "result": state[job.name], "attempts": 0}
            continue
        inputs = {n: out[n]["result"] for n in job.needs}
        res = {"status": "failed", "result": None, "attempts": 0}
        for _ in range(job.retries + 1):
            res["attempts"] += 1
            try:
                res["result"] = job.fn(inputs)
            except Exception:
                continue
            res["status"] = "done"
            break
        out[job.name] = res
        if state_path:
            if res["status"] == "done":
                state[job.name] = res["result"]
            else:
                state.pop(job.name, None)
            _save(state_path, state)
    return {j.name: out[j.name] for j in jobs}
'''})

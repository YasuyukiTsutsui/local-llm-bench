# Cache

## 公開するもの
- `Cache(capacity, clock=time.monotonic, on_evict=None)`: `capacity` は、入れておける `size` の合計(1以上の整数)。`clock()` は今の時刻を秒で返す。
- `put(key, value, ttl=None, priority=0, size=1)`
- `get(key, default=None)`
- `delete(key) -> bool`
- `touch(key, ttl) -> bool`
- `get_or_load(key, loader, ttl=None, priority=0, size=1)`
- `resize(capacity)`
- `purge() -> int`
- `keys() -> list`
- `key in cache`、`len(cache)`(項目の数。size の合計ではない)
- `stats() -> dict`

## 期限
- `ttl` は秒。`None` は期限なし。0以下は `ValueError`。
- 入れた時刻 + ttl になった瞬間から期限切れ。
- 上の公開する操作は、どれも最初に、期限の切れた項目を全部取り除く。だから期限切れの項目は、どの操作からも「ない」ものに見える。

## 容量と追い出し
- `capacity` が1以上の整数でなければ `ValueError`。`size` が1以上の整数でないか、`capacity` より大きいときも `ValueError`。失敗した `put` は何も変えない(同じキーの前の値も残る)。
- `put` で合計が `capacity` を超えるときは、超えなくなるまで1件ずつ取り除く。選ぶのは `priority` がいちばん小さいもの。同じなら、使ったのがいちばん古いもの。
- いま入れようとしている項目は、優先度がいちばん低くても取り除かない。
- すでにあるキーへの `put` は置き換え。値・期限・priority・size はすべて今回の指定になる(省いたものは既定値)。前の値の size は合計に数えない。

## 「使う」とは
`put`、値が見つかった `get`、値が見つかった `get_or_load` だけ。`in`、`keys`、`len`、`touch`、`stats` は順番を変えない。

## 各操作
- `get`: あれば値(`None` を入れていれば `None`)、なければ `default`。
- `delete`: 消したら `True`、なければ `False`。
- `touch(key, ttl)`: 期限を「今 + ttl」に付け直す(`None` は期限なし)。あれば `True`、なければ `False`。`ttl` が0以下なら `ValueError`(何も変えない)。
- `get_or_load`: あればその値を返し、`loader` は呼ばない。なければ `loader()` を1回呼び、結果を指定の `ttl` `priority` `size` で入れて返す。期限は入れた時点から数える。`loader` が例外を投げたら何も入れず、例外はそのまま出す。
- `resize(capacity)`: 上限を変える。まず、`size` が新しい上限より大きい項目を全部取り除き、それでも合計が超えるなら、追い出しと同じ順で取り除く。
- `purge()`: この呼び出しで取り除いた期限切れの数を返す。
- `keys()`: 追い出される順(次に追い出されるものが先頭)のリスト。

## 通知と統計
- `on_evict(key, value, reason)` は、項目を期限切れ(`reason` は `"expired"`)か容量(`"capacity"`)で取り除いたときに、取り除いたあとで1件につき1回呼ぶ。容量で複数取り除くときは、取り除いた順に呼ぶ。
- `delete` と置き換えでは呼ばない。
- `stats()` は `{"hits": 数, "misses": 数, "evictions": 数, "expirations": 数, "size": 今の size の合計}`。
  - `hits` `misses` は `get` と `get_or_load` だけで数える(`loader` が失敗しても miss は数える)。
  - `evictions` は容量で、`expirations` は期限切れで取り除いた数。

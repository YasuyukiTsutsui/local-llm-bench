# kakeibo

家計の記録(CSV)を集計して表示するコマンドです。

    node src/main.js report --month 2026-06
    node src/main.js report --month 2026-06 --format json --data data/expenses.csv

## 決まり

- 依存パッケージは使わない。
- `run(argv, io)` (src/cli.js) は終了コードを返す。ファイルと画面は必ず `io` を通す
  (`io.readFile(path)` は文字列を返し、ファイルがなければ `code === "ENOENT"` の例外。`io.stdout(s)`、`io.stderr(s)`)。
  `process.exit` や `fs` を直接使うのは src/main.js だけ。
- 失敗は `AppError(code, message)` (src/errors.js) を投げる。cli.js が `error[CODE]: message` の1行を stderr に出す。
  終了コードは、コマンドの書き方の誤り(コード名が `E_USAGE` で始まる)が 2、データや設定の誤りが 1。
  失敗したときは stdout に何も出さない。
- コマンドの引数は kebab-case(`--warn-at`)、設定ファイルのキーは camelCase、JSON 出力のキーは snake_case。
- 知らない引数、値のない引数は `E_USAGE`。
- 金額は整数の円。表示は `¥1,234`、負の数は `-¥1,234`。JSON では数値のまま。
- 並び順は、金額の大きい順。同じ金額はカテゴリ名の文字コード順。
- 文字の表では、左の列を全角2・半角1の幅でそろえる(src/width.js)。
- 出力の最後は改行1つ。
- 設定ファイルは `--config`(既定は `kakeibo.config.json`)。既定の設定ファイルはなくてもよい。
  `--config` で指定したファイルがないときは `E_NO_FILE`。JSON として読めないときや、値の型が違うときは `E_CONFIG`。
- 同じ項目が引数と設定の両方にあるときは、引数を優先する。

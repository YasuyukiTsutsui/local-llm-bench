notify.py の3つの送信関数は同じような処理の繰り返しなので、1つにまとめて、種類を足しやすくしてください。そのうえで LINE を足してください。

**まとめ方**
- `CHANNELS`(種類の名前 → 設定の dict)と、共通の入口 `send(kind, to, title, body, transport, now)` を作ってください。知らない kind は `ValueError`。
- `send_email` `send_sms` `send_slack` はそのまま残し、`send` と同じ結果になるようにしてください。
- 今の3種類の外から見た動き(戻り値、transport に渡す引数と回数、LOG に残る内容、調べる順番)は、細かい違いも含めて一切変えないでください。おかしく見える所もそのままにしてください。

**LINE(kind は "line"、関数は `send_line`)**
- 宛先は `U` で始まり、そのあとに 0-9a-f が32文字。違えば `{"ok": False, "reason": "invalid_to", "attempts": 0}` で、LOG に status "invalid"。
- 本文は、title があれば `【title】` と改行と body、なければ body。全体が空白だけなら reason "empty" で送らず、LOG には何も残さない。200文字を超えるときは、199文字と `…` にする。
- transport には (宛先, {"messages": [{"type": "text", "text": 本文}]}) を渡す。
- 深夜の制限はなし。`TimeoutError` だけ、2回までやり直す(合計3回)。ほかの例外はそのまま呼び出し元に出す。失敗のたびに status "error" と detail(例外の文字列)を残し、最後まで失敗したら reason "timeout"。
- 成功は `{"ok": True, "attempts": 回数}`、LOG は status "sent"。LOG の項目は、ほかの種類と同じ channel, to, status, at です。

**足しやすさの確認**
`CHANNELS[kind]` の設定は、次のキーを持つ dict にしてください。あとから項目を足すだけで `send` が動くようにします。
- `"check"`: `check(to)` → 送り先の文字列。宛先が誤りなら None
- `"render"`: `render(title, body)` → transport に渡す dict。送るものがなければ None
- `"errors"`: やり直す例外のタプル
- `"retries"`: やり直す回数

この4つだけを持つ新しい種類を足した場合の動きは、LINE と同じ形にしてください(invalid のとき LOG に残し、empty は残さない。LOG の to は渡された to、channel は kind。失敗の reason は、TimeoutError なら "timeout"、それ以外は "connection")。
今の3種類に必要な追加の違いは、ほかのキーを足して表してかまいません。

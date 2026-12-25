"""画像課題を作る。 uv run --no-project --with pillow python bench/make_images.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
OUT = Path(__file__).parent.parent / "images" / "bench"
F = lambda n, f="meiryo.ttc": ImageFont.truetype("C:/Windows/Fonts/" + f, n)

im = Image.new("RGB", (900, 560), "#f3f4f6"); d = ImageDraw.Draw(im)
d.text((30, 20), "設定", font=F(32), fill="#111"); d.text((720, 32), "バージョン 3.12.7", font=F(18), fill="#666")
for i, t in enumerate(("一般", "録音", "表示", "詳細")):
    x = 30 + i * 140; on = t == "録音"
    d.rounded_rectangle((x, 90, x + 125, 135), 8, fill="#2563eb" if on else "#e5e7eb"); d.text((x + 40, 98), t, font=F(20), fill="#fff" if on else "#333")
for i, (t, v) in enumerate((("自動保存", True), ("通知音", False), ("保存間隔", "15分"), ("保存先", "D:\\録音\\2026"))):
    y = 170 + i * 90; d.rounded_rectangle((30, y, 870, y + 74), 10, fill="#fff"); d.text((55, y + 20), t, font=F(22), fill="#111")
    if isinstance(v, bool):
        d.rounded_rectangle((770, y + 20, 840, y + 54), 17, fill="#16a34a" if v else "#9ca3af"); cx = 823 if v else 787; d.ellipse((cx - 13, y + 24, cx + 13, y + 50), fill="#fff")
    else: d.text((840, y + 20), v, font=F(22), fill="#111", anchor="ra")
im.save(OUT / "img-settings.png")

im = Image.new("RGB", (900, 480), "#fff"); d = ImageDraw.Draw(im); d.text((40, 20), "2026年度 上期 予算と実績(万円)", font=F(24), fill="#111")
xs = (60, 420, 620, 840)
for i, r in enumerate((("部署", "予算", "実績", "差"), ("開発", "1,280", "1,315", "+35"), ("営業", "940", "872", "-68"), ("広報", "310", "298", "-12"), ("総務", "455", "461", "+6"), ("品質保証", "688", "601", "-87"))):
    y = 80 + i * 62; d.rectangle((40, y, 860, y + 62), fill="#dbeafe" if i == 0 else "#fff" if i % 2 else "#f3f4f6", outline="#9ca3af")
    for j, (x, c) in enumerate(zip(xs, r)): d.text((x, y + 16), c, font=F(22), fill="#b91c1c" if c.startswith("-") else "#111", anchor=None if j == 0 else "ra")
im.save(OUT / "img-table.png")

im = Image.new("RGB", (960, 560), "#fff"); d = ImageDraw.Draw(im); d.text((40, 15), "月ごとの再生回数(千回)", font=F(24), fill="#111")
Y = lambda v: 480 - v * 4
for v in range(0, 101, 20): d.line((90, Y(v), 920, Y(v)), fill="#d1d5db"); d.text((78, Y(v) - 13), str(v), font=F(18), fill="#444", anchor="ra")
pts = [(150 + i * 140, Y(v)) for i, v in enumerate((20, 50, 40, 60, 90, 70))]
d.line(pts, fill="#2563eb", width=4)
for i, (x, y) in enumerate(pts): d.ellipse((x - 7, y - 7, x + 7, y + 7), fill="#2563eb"); d.text((x, 495), f"{4 + i}月", font=F(20), fill="#111", anchor="ma")
im.save(OUT / "img-chart.png")

im = Image.new("RGB", (1100, 620), "#1e1e1e"); d = ImageDraw.Draw(im); y = 20
for t, c in (("PS D:\\work\\kana> python train.py --config base.toml", "#fff"), ("[config] base.toml", "#9cdcfe"), ("  batch_size  = 32", "#ccc"), ("  sample_rete = 32000", "#ccc"), ("  n_mels      = 128", "#ccc"),
             ("Traceback (most recent call last):", "#f48771"), ('  File "D:\\work\\kana\\train.py", line 112, in <module>', "#f48771"), ("    main()", "#f48771"), ('  File "D:\\work\\kana\\train.py", line 88, in main', "#f48771"), ("    data = build_loader(cfg)", "#f48771"),
             ('  File "D:\\work\\kana\\loader.py", line 47, in build_loader', "#f48771"), ('    sr = cfg["sample_rate"]', "#f48771"), ('         ~~~^^^^^^^^^^^^^^^', "#f48771"), ("KeyError: 'sample_rate'", "#f48771"), ("PS D:\\work\\kana>", "#fff")):
    d.text((24, y), t, font=F(22, "consola.ttf"), fill=c); y += 38
im.save(OUT / "img-error.png")

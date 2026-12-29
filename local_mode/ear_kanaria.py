"""Kanaria v1.0(日本語専用の音声認識)。CPU だけで約0.1秒、VRAM は使わない。

本体は配布元の見本(<フォルダ>/examples/v1_0/python/kanaria.py)をそのまま使う。ここで足しているのは3つ。
- 声のないところを除く。除かないと、無音でも「うん。」などと書く
- 1回に60秒までしか聞けないので、長い話は息つぎの所で分ける
- 「八千九十一」のような大きな数を、算用数字に直す
"""
import importlib.util
import io
import re
import unicodedata
from pathlib import Path

RATE = 16000
LONGEST = 25      # 秒。1回に聞かせる長さの上限

# ---- 数字 ----

ONES = {c: i for i, c in enumerate("〇一二三四五六七八九")} | {str(i): i for i in range(10)}
TENS = {"十": 10, "百": 100, "千": 1000}
BIG = {"万": 10 ** 4, "億": 10 ** 8}
COUNTED = "番目|つ目|枚|人|円|個|本|件|時(?!的|停止|保存)|分|秒|行|列|倍|台|ページ|パーセント|日|月|年|回(?!り)|ギガ|メガ|キロ"
# 1つ目のかっこは、数ではない決まり文句
RUN = re.compile("(三三五五|七五三|四六時中|五十歩百歩|五十音|十分(?=[なにでだ、。]|$)|万一)|[0-9〇一二三四五六七八九十百千万億]+")


def value(run):
    """「八千九十一」「1万2000」「二〇二六」を数にする。"""
    total = part = cur = 0
    for c in run:
        if c in ONES:
            cur = cur * 10 + ONES[c]
        elif c in TENS:
            part, cur = part + (cur or 1) * TENS[c], 0
        else:
            total, part, cur = total + (part + cur or 1) * BIG[c], 0, 0
    return total + part + cur


def runs(text):
    """[(書かれたままの数, 直後が数える言葉か)]。全角は半角に、「12,000」は「12000」にそろえる。"""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", unicodedata.normalize("NFKC", text))
    return [(m[0], bool(re.match(COUNTED, text[m.end():]))) for m in RUN.finditer(text) if not m[1]]


def write_digits(text):
    """はっきり数だと分かる、大きな漢数字だけを直す。「一時的」「二三日」「もう一度」などはそのまま。"""
    def fix(m):
        s = m[0]
        unit = re.search("[十百千万億]", s)
        if m[1] or re.search("[0-9]", s) or not re.search("[一二三四五六七八九]", s) or (unit and re.search("[一二三四五六七八九]{2}", s)):
            return s
        return str(value(s)) if len(s) >= 3 or (unit and len(s) == 2 and re.match(COUNTED, text[m.end():])) else s
    return RUN.sub(fix, text)


# ---- 聞き取り ----

def decode(audio):
    """録音(webm や wav)を、16kHz の波形にする。"""
    from faster_whisper.audio import decode_audio
    return decode_audio(io.BytesIO(audio), sampling_rate=RATE)


def split(stamps, longest=LONGEST * RATE):
    """声のある所の一覧を、長すぎない範囲にまとめる。[(始め, 終わり)]"""
    out = []
    for s in stamps:
        if out and s["end"] - out[-1][0] <= longest:
            out[-1] = (out[-1][0], s["end"])
        else:
            out.append((s["start"], s["end"]))
    return out


def join(parts):
    """分けて聞いた文をつなぐ。切れ目に句読点がなければ「、」を入れる。"""
    out = ""
    for p in filter(None, parts):
        out += ("、" if out and out[-1] not in "、。!?!?" else "") + p
    return out


class Kanaria:
    def __init__(self, folder):
        folder = Path(folder)
        spec = importlib.util.spec_from_file_location("kanaria_example", folder / "examples/v1_0/python/kanaria.py")
        self.lib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.lib)
        # threads は渡さない。渡すと onnxruntime の設定がこのプロセス全体で変わり、無音の判定が動かなくなる
        self.model = self.lib.Kanaria(folder / "onnx/v1_0", search="beam")
        import numpy
        self.read(numpy.random.default_rng(0).standard_normal(RATE).astype("float32") * 0.01)   # 最初の一言を待たせない
        self.speech(numpy.zeros(RATE, dtype="float32"))

    def read(self, wave):
        return self.model.text(self.model.infer(self.lib.fbank(self.lib.prepare_audio(wave))))

    def speech(self, wave):
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        return get_speech_timestamps(wave, VadOptions(max_speech_duration_s=LONGEST), sampling_rate=RATE)

    def hear(self, wave):
        return write_digits(join(self.read(wave[a:b].copy()) for a, b in split(self.speech(wave))))

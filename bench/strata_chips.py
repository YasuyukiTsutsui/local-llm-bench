"""非検閲版 chips-iq3m を、起動画面を通さず Strata のエンジンに直接読ませて測る。"""
import subprocess
import sys

from engine_compare import HERE, PORT, stop, strata

GGUF = "F:/llm/models/Kujirachan/Muse-Glimmer-1.5-30B-CHiPS-Abliterated-GGUF/Muse-Glimmer-1.5-30B-CHiPS-Abliterated-UD-IQ3_M.gguf"
reps, ctx = (sys.argv[1:] + ["1", "65536"][len(sys.argv) - 1:])[:2]      # 回数 文脈の長さ
p = strata("strata-chips", True, 1, GGUF, int(ctx))
try:
    subprocess.run([sys.executable, "-X", "utf8", str(HERE / "engine_speed.py"), "--tag", f"strata-chips-{ctx}", "--reps", reps,
                    "--ctx", ctx, "--no-image", "--url", f"http://127.0.0.1:{PORT}", "--name", "glimmer-gsq-rco-iq3_s"], timeout=50)
finally:
    stop(p)

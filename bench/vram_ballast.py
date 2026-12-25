"""VRAM を指定した MiB だけ占有し、標準入力が閉じるか止められるまで待つ。ほかのアプリが GPU を使っている状況の再現用。"""
import ctypes
import sys
import time

cu = ctypes.WinDLL("nvcuda.dll")
ctx, ptr, size = ctypes.c_void_p(), ctypes.c_uint64(), int(sys.argv[1]) << 20
for r in (cu.cuInit(0), cu.cuCtxCreate_v2(ctypes.byref(ctx), 0, 0), cu.cuMemAlloc_v2(ctypes.byref(ptr), ctypes.c_size_t(size)),
          cu.cuMemsetD8_v2(ptr, ctypes.c_ubyte(1), ctypes.c_size_t(size))):
    if r:
        sys.exit(f"CUDA のエラー {r}")
print("確保した", flush=True)
while True:      # 使い続けないと、Windows が主メモリへ追い出す
    cu.cuMemsetD8_v2(ptr, ctypes.c_ubyte(1), ctypes.c_size_t(size))
    time.sleep(1)

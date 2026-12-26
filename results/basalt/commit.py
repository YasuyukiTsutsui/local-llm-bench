import psutil,ctypes
class P(ctypes.Structure): _fields_=[("cb",ctypes.c_ulong)]+[(n,ctypes.c_size_t) for n in "total limit peak ptotal pavail syscache kt kp knp page".split()]+[("h",ctypes.c_ulong),("pr",ctypes.c_ulong),("t",ctypes.c_ulong)]
def commit():
    p=P(); p.cb=ctypes.sizeof(p); ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(p),p.cb); return round(p.total*p.page/2**30,1),round(p.limit*p.page/2**30,1),round(p.peak*p.page/2**30,1)
if __name__=="__main__":
    print("コミット 使用/上限/最大 GiB",commit(),"空き RAM GiB",round(psutil.virtual_memory().available/2**30,1))
    for q in sorted(psutil.process_iter(["name","memory_info"]),key=lambda q:-(q.info["memory_info"].private if q.info["memory_info"] else 0))[:8]: print(q.info["name"],round(q.info["memory_info"].private/2**30,1))

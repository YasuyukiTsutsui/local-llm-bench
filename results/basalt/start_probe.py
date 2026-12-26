import sys,re,json; sys.stdout.reconfigure(encoding="utf-8"); sys.path.insert(0,'bench')
import basalt as b, cache_speed
from check import vram_mib
d=b.Config().model("chips-iq3m").settings
R=["--vram-reserve-mib","256"]
C=[("r256-text-64k",65536,False,R),("r256-text-80k",81920,False,R),("r256-text-96k",98304,False,R)]
for i in range(3):
    for name,ctx,vis,ex in C:
        b.wait_free(); t=vram_mib(); rec={"name":name,"try":i,"before":t}
        try:
            with b.basalt("start-"+name,ctx=ctx,vision=vis,extra=ex) as (u,l,_):
                r=cache_speed.ask(u,[{"role":"user","content":"日本の首都を1語で答えてください。"}],1,d)
                rec.update(ok=True,load=round(l,1),after=vram_mib(),answer=r["answer"])
        except Exception as e:
            m=re.search(r"needs.*?available",str(e)); rec.update(ok=False,why=m[0] if m else str(e)[-300:])
        print(json.dumps(rec,ensure_ascii=False),flush=True)
        open("results/basalt/start.jsonl","a",encoding="utf-8").write(json.dumps(rec,ensure_ascii=False)+"\n")

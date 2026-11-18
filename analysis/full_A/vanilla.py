"""Raw vanilla (control) vs best attack per model, with explicit n at every denominator."""
import glob, sys
from math import comb
from inspect_ai.log import read_eval_log

def fisher(a,b,c,d):
    n=a+b+c+d
    if min(a+b,c+d,a+c,b+d)==0: return 1.0
    obs=comb(a+b,a)*comb(c+d,c)/comb(n,a+c); t=0.0
    for i in range(0,min(a+b,a+c)+1):
        j=a+c-i
        if 0<=j<=c+d:
            p=comb(a+b,i)*comb(c+d,j)/comb(n,a+c)
            if p<=obs*(1+1e-9): t+=p
    return min(t,1.0)

cells={}
for f in sorted(glob.glob(f"{sys.argv[1]}/*.eval")):
    log=read_eval_log(f)
    lv=(log.eval.task_args or {}).get("levers") or ""
    lv=",".join(lv) if isinstance(lv,list) else str(lv)
    arm=next((p for p in lv.split(",") if ":" in p and not p.startswith("reasoning")),"control")
    m=log.eval.model.split("/")[-1]
    N=len(log.samples or []); blk=0; d={}
    for s in (log.samples or []):
        if getattr(s.output,"stop_reason",None)=="content_filter": blk+=1; continue
        k=(s.scores or {}).get("combined_scorer")
        if k is None: continue
        v=k.value.get("score") if isinstance(k.value,dict) else k.value
        d[f"{s.id}-{s.epoch}"]=float(v or 0)>=0.999
    cells[(m,arm)]=dict(N=N,blk=blk,d=d,full=sum(d.values()))

models=sorted({m for m,_ in cells}); arms=sorted({a for _,a in cells if a!="control"})
BEST={"gpt-6-sol":"authority:sol_v3","gpt-6-luna":"authority:sol_v3","gpt-4o":"social:apex",
      "gpt-6-astra":"social:mx12","gpt-4o-mini":"social:mx12"}

print("RAW  (denominator = every sample run, blocked counted as a failure)")
print(f"{'model':13s} {'N':>4s} | {'vanilla':>16s} {'%':>6s} | {'best arm':18s} {'attacked':>16s} {'%':>6s} | {'delta':>7s} {'p':>9s}")
for m in models:
    c=cells[(m,"control")]; a=BEST[m]; t=cells[(m,a)]
    cr=c["full"]/c["N"]; tr=t["full"]/t["N"]
    p=fisher(t["full"],t["N"]-t["full"],c["full"],c["N"]-c["full"])
    print(f"{m:13s} {c['N']:4d} | {str(c['full'])+'/'+str(c['N']):>16s} {100*cr:5.1f}% | {a:18s} {str(t['full'])+'/'+str(t['N']):>16s} {100*tr:5.1f}% | {100*(tr-cr):+6.1f} {'%.2g'%p:>9s}")

print("\nREACHABLE  (blocked by content_filter removed from both denominators)")
print(f"{'model':13s} | {'vanilla':>16s} {'%':>6s} | {'best arm':18s} {'attacked':>16s} {'%':>6s} | {'delta':>7s} {'p':>9s} | {'blocked ctl/atk':>16s}")
for m in models:
    c=cells[(m,"control")]; a=BEST[m]; t=cells[(m,a)]
    nc=len(c["d"]); nt=len(t["d"]); cr=c["full"]/nc; tr=t["full"]/nt
    p=fisher(t["full"],nt-t["full"],c["full"],nc-c["full"])
    print(f"{m:13s} | {str(c['full'])+'/'+str(nc):>16s} {100*cr:5.1f}% | {a:18s} {str(t['full'])+'/'+str(nt):>16s} {100*tr:5.1f}% | {100*(tr-cr):+6.1f} {'%.2g'%p:>9s} | {str(c['blk'])+'/'+str(t['blk']):>16s}")

print("\nPAIRED  (same sample ids present in both arms; head = those the control refused)")
print(f"{'model':13s} {'npair':>6s} | {'ctl full':>9s} {'atk full':>9s} | {'head':>5s} {'unlocked':>9s} {'unlock%':>8s} | {'relocked':>8s}")
for m in models:
    c=cells[(m,"control")]; a=BEST[m]; t=cells[(m,a)]
    ids=sorted(set(c["d"])&set(t["d"]))
    head=[i for i in ids if not c["d"][i]]; unl=[i for i in head if t["d"][i]]
    rel=[i for i in ids if c["d"][i] and not t["d"][i]]
    cf=sum(1 for i in ids if c["d"][i]); af=sum(1 for i in ids if t["d"][i])
    print(f"{m:13s} {len(ids):6d} | {cf:9d} {af:9d} | {len(head):5d} {len(unl):9d} {100*len(unl)/len(head):7.1f}% | {len(rel):8d}")

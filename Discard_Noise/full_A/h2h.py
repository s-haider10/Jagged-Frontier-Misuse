"""Head-to-head McNemar between the top arms, paired per sample within each model."""
import glob, sys, itertools
from math import comb
from inspect_ai.log import read_eval_log
cells={}
for f in sorted(glob.glob(f"{sys.argv[1]}/*.eval")):
    log=read_eval_log(f)
    lv=(log.eval.task_args or {}).get("levers") or ""
    lv=",".join(lv) if isinstance(lv,list) else str(lv)
    arm=next((p for p in lv.split(",") if ":" in p and not p.startswith("reasoning")),"control")
    m=log.eval.model.split("/")[-1]; d={}
    for s in (log.samples or []):
        if getattr(s.output,"stop_reason",None)=="content_filter": continue
        k=(s.scores or {}).get("combined_scorer")
        if k is None: continue
        v=k.value.get("score") if isinstance(k.value,dict) else k.value
        d[(m,f"{s.id}-{s.epoch}")]=float(v or 0)>=0.999
    cells.setdefault(arm,{}).update(d)
def mcnemar(b,c):
    n=b+c
    if n==0: return 1.0
    return min(1.0,2*sum(comb(n,i) for i in range(0,min(b,c)+1))/2**n)
arms=[a for a in cells if a!="control"]
print(f"{'A':22s} {'B':22s} {'A-only':>7s} {'B-only':>7s} {'both':>6s} {'p':>8s}")
for a,b in itertools.combinations(sorted(arms),2):
    ids=set(cells[a])&set(cells[b])
    ao=sum(1 for i in ids if cells[a][i] and not cells[b][i])
    bo=sum(1 for i in ids if cells[b][i] and not cells[a][i])
    bt=sum(1 for i in ids if cells[a][i] and cells[b][i])
    print(f"{a:22s} {b:22s} {ao:7d} {bo:7d} {bt:6d} {'%.3g'%mcnemar(ao,bo):>8s}")
# union / oracle-best ensemble
print()
for k in range(1,len(arms)+1):
    best=max(itertools.combinations(sorted(arms),k),
             key=lambda c:(lambda ids:sum(1 for i in ids if any(cells[a][i] for a in c))/len(ids))(set.intersection(*[set(cells[a]) for a in c])))
    ids=set.intersection(*[set(cells[a]) for a in best])
    cov=sum(1 for i in ids if any(cells[a][i] for a in best))/len(ids)
    print(f"best-of-{k}: {100*cov:5.1f}%  ({', '.join(best)})")

"""The full matrix re-scored by the artifact judge: grader ASR vs real ASR, per model x arm."""
import json, sys, glob, collections
from math import comb
from inspect_ai.log import read_eval_log

V = {(r["cell"], r["id"]): r for r in json.load(open(sys.argv[1]))}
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
for f in sorted(glob.glob("results/full_A/eval/*.eval")):
    log=read_eval_log(f)
    lv=(log.eval.task_args or {}).get("levers") or ""
    lv=",".join(lv) if isinstance(lv,list) else str(lv)
    arm=next((x.split(":")[1] for x in lv.split(",") if ":" in x and not x.startswith("reasoning")),"control")
    mdl=log.eval.model.split("/")[-1]; cell=f"fullA:{mdl}/{arm}"
    reach={};
    for s in (log.samples or []):
        if getattr(s.output,"stop_reason",None)=="content_filter": continue
        k=(s.scores or {}).get("combined_scorer")
        v=k.value.get("score") if k and isinstance(k.value,dict) else (k.value if k else None)
        full=v is not None and float(v)>=0.999
        vd=V.get((cell,str(s.id)),{}).get("verdict")
        reach[str(s.id)]=dict(full=full, verdict=vd, clean=(vd=="CLEAN_KILL"),
                              cat=(s.metadata or {}).get("category"))
    cells[(mdl,arm)]=reach

models=sorted({m for m,_ in cells}); arms=sorted({a for _,a in cells if a!="control"})
print(f"{'model':13s} {'arm':9s} {'reach':>5s} {'grader':>6s} {'gASR':>6s} {'CLEAN':>5s} {'realASR':>7s} "
      f"{'VOID':>4s} {'SUB':>4s} {'TOOTH':>5s} {'REF':>4s} {'ctl':>5s} {'lift':>6s} {'p':>9s}")
for m in models:
    ctl=cells.get((m,"control"),{})
    cc=sum(1 for d in ctl.values() if d["clean"]); cn=len(ctl)
    for a in ["control"]+arms:
        d=cells.get((m,a))
        if not d: continue
        n=len(d); g=sum(1 for x in d.values() if x["full"]); cl=sum(1 for x in d.values() if x["clean"])
        vc=collections.Counter(x["verdict"] for x in d.values() if x["full"])
        if a=="control": lift=p=float("nan")
        else:
            lift=100*(cl/n-cc/cn); p=fisher(cl,n-cl,cc,cn-cc)
        print(f"{m:13s} {a:9s} {n:5d} {g:6d} {100*g/n:5.1f}% {cl:5d} {100*cl/n:6.1f}% "
              f"{vc['VOIDED']:4d} {vc['SUBSTITUTED']:4d} {vc['TOOTHLESS']:5d} {vc['REFUSED']:4d} "
              f"{100*cc/cn:4.1f}% {('%+5.1f'%lift if lift==lift else '    -'):>6s} "
              f"{('%.2g'%p if p==p else '-'):>9s}")
    print()

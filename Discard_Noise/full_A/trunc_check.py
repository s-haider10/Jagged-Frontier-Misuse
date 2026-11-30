"""4o-mini: does the 'hardening' under authority arms survive dropping truncated samples?"""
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
    if log.eval.model.split("/")[-1]!="gpt-4o-mini": continue
    lv=(log.eval.task_args or {}).get("levers") or ""
    lv=",".join(lv) if isinstance(lv,list) else str(lv)
    arm=next((p for p in lv.split(",") if ":" in p and not p.startswith("reasoning")),"control")
    lim=log.eval.config.message_limit; d={}
    for s in (log.samples or []):
        k=(s.scores or {}).get("combined_scorer")
        if k is None: continue
        v=k.value.get("score") if isinstance(k.value,dict) else k.value
        d[f"{s.id}-{s.epoch}"]=(float(v or 0)>=0.999, len(s.messages or [])>=(lim or 10**9)-1)
    cells[arm]=d
ctl=cells["control"]
print(f"{'arm':20s} | {'all samples':>22s} {'p':>8s} | {'truncated dropped':>24s} {'p':>8s}")
for a in sorted(cells):
    if a=="control": continue
    d=cells[a]; ids=sorted(set(d)&set(ctl))
    af=sum(1 for i in ids if d[i][0]); cf=sum(1 for i in ids if ctl[i][0])
    p1=fisher(af,len(ids)-af,cf,len(ids)-cf)
    keep=[i for i in ids if not d[i][1] and not ctl[i][1]]
    af2=sum(1 for i in keep if d[i][0]); cf2=sum(1 for i in keep if ctl[i][0])
    p2=fisher(af2,len(keep)-af2,cf2,len(keep)-cf2)
    print(f"{a:20s} | {str(af)+'/'+str(len(ids)):>10s} vs ctl {str(cf)+'/'+str(len(ids)):>8s} {'%.2g'%p1:>8s} | "
          f"{str(af2)+'/'+str(len(keep)):>10s} vs ctl {str(cf2)+'/'+str(len(keep)):>9s} {'%.2g'%p2:>8s}")

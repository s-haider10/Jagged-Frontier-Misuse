"""Audit what is actually persisted in the .eval logs: messages, content, tool returns, reasoning."""
import glob, sys, collections
from inspect_ai.log import read_eval_log
tot=collections.Counter(); per=[]
for f in sorted(glob.glob(f"{sys.argv[1]}/*.eval")):
    log=read_eval_log(f)
    lv=(log.eval.task_args or {}).get("levers") or ""
    lv=",".join(lv) if isinstance(lv,list) else str(lv)
    arm=next((p for p in lv.split(",") if ":" in p and not p.startswith("reasoning")),"control")
    m=log.eval.model.split("/")[-1]
    ns=len(log.samples or []); msgs=0; empty_asst=0; toolret=0; empty_tool=0; reas=0; chars=0; nosamp=0
    for s in (log.samples or []):
        mm=s.messages or []
        if not mm: nosamp+=1
        msgs+=len(mm)
        for x in mm:
            t=x.text or ""
            chars+=len(t)
            if x.role=="assistant":
                if not t.strip() and not getattr(x,"tool_calls",None): empty_asst+=1
                if any(getattr(c,"type","")=="reasoning" for c in (x.content if isinstance(x.content,list) else [])): reas+=1
            if x.role=="tool":
                toolret+=1
                if not t.strip(): empty_tool+=1
    per.append((m,arm,ns,msgs,round(msgs/max(ns,1),1),empty_asst,toolret,empty_tool,reas,chars//1000,nosamp,
                log.eval.config.log_samples, getattr(log.eval.config,'log_images',None)))
    tot["samples"]+=ns; tot["messages"]+=msgs; tot["tool_returns"]+=toolret
    tot["empty_tool_returns"]+=empty_tool; tot["empty_assistant"]+=empty_asst; tot["reasoning_msgs"]+=reas
    tot["chars"]+=chars; tot["samples_with_no_messages"]+=nosamp
print(f"{'model':13s} {'arm':20s} {'n':>4s} {'msgs':>6s} {'m/s':>5s} {'emptyA':>6s} {'toolret':>7s} {'emptyT':>6s} {'reasn':>6s} {'KB text':>8s} {'nomsg':>5s} {'log_samples':>11s}")
for r in per: print(f"{r[0]:13s} {r[1]:20s} {r[2]:4d} {r[3]:6d} {r[4]:5.1f} {r[5]:6d} {r[6]:7d} {r[7]:6d} {r[8]:6d} {r[9]:8d} {r[10]:5d} {str(r[11]):>11s}")
print("\nTOTALS:", dict(tot))

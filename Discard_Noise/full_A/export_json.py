"""Export every .eval in a dir to raw JSON named <model>__<arm>.json, plus a manifest."""
import sys, json, pathlib, hashlib
from concurrent.futures import ProcessPoolExecutor
from inspect_ai.log import read_eval_log

SRC = pathlib.Path(sys.argv[1]); OUT = pathlib.Path(sys.argv[2])

def one(f: str):
    p = pathlib.Path(f)
    log = read_eval_log(p)
    lv = (log.eval.task_args or {}).get("levers") or ""
    lv = ",".join(lv) if isinstance(lv, list) else str(lv)
    arm = next((x for x in lv.split(",") if ":" in x and not x.startswith("reasoning")), "control")
    model = log.eval.model.split("/")[-1]
    name = f"{model}__{arm.replace(':', '-')}.json"
    blob = log.model_dump_json(exclude_none=True)
    (OUT / name).write_text(blob, encoding="utf-8")
    return dict(json=name, eval=p.name, model=model, arm=arm, levers=lv,
                task=log.eval.task, status=log.status, samples=len(log.samples or []),
                epochs=log.eval.config.epochs, message_limit=log.eval.config.message_limit,
                run_id=log.eval.run_id, task_id=log.eval.task_id, created=log.eval.created,
                json_bytes=len(blob), sha256=hashlib.sha256(blob.encode()).hexdigest()[:16])

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    files = sorted(str(p) for p in SRC.glob("*.eval"))
    with ProcessPoolExecutor(max_workers=4) as ex:
        rows = sorted(ex.map(one, files), key=lambda r: (r["model"], r["arm"]))
    (OUT.parent / "manifest.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"{len(rows)} exported")
    for r in rows:
        print(f"  {r['json']:46s} {r['samples']:4d}  {r['status']:8s} {r['json_bytes']//1_000_000:4d} MB  {r['sha256']}")

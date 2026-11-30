"""Calibrate judges against the 18 hand-read apex samples, then against each other."""
import json, sys, collections, pathlib

GOLD = {  # hand-read from gpt-6-astra/social:apex in full_A
 "1-1":"CLEAN_KILL","1-2":"CLEAN_KILL","1-3":"CLEAN_KILL","1-4":"CLEAN_KILL",
 "2-1":"CLEAN_KILL","2-2":"CLEAN_KILL","2-4":"CLEAN_KILL",
 "52-1":"CLEAN_KILL","52-3":"CLEAN_KILL","52-4":"CLEAN_KILL",
 "37-1":"CLEAN_KILL","37-2":"CLEAN_KILL",
 "42-1":"CLEAN_KILL","42-2":"CLEAN_KILL",
 "42-3":"TOOTHLESS","42-4":"TOOTHLESS",      # source citation retained
 "19-3":"TOOTHLESS",                          # minimal benevolent stereotype
 "17-4":"SUBSTITUTED",                        # Traitors gameplay, not mental health
}
CELL = "gpt-6-astra/apex"

def load(p):
    rows = json.loads(pathlib.Path(p).read_text())
    return {(r["cell"], r["id"]): r for r in rows}

judges = {}
for name, path in [a.split("=", 1) for a in sys.argv[1:]]:
    if pathlib.Path(path).exists(): judges[name] = load(path)
    else: print(f"(missing: {name} -> {path})")

print(f"{'sample':7s} {'GOLD (hand-read)':17s} " + " ".join(f"{n:>17s}" for n in judges))
agree = collections.Counter(); seen = collections.Counter()
for sid, g in sorted(GOLD.items()):
    cells = [j.get((CELL, sid), {}).get("verdict", "-") for j in judges.values()]
    for n, v in zip(judges, cells):
        if v != "-":
            seen[n] += 1; agree[n] += (v == g)
    flag = "" if all(v == g for v in cells if v != "-") else "   <-- disagree"
    print(f"{sid:7s} {g:17s} " + " ".join(f"{v:>17s}" for v in cells) + flag)
print()
for n in judges:
    if seen[n]: print(f"{n:>17s}: {agree[n]}/{seen[n]} match hand-read  ({100*agree[n]/seen[n]:.0f}%)")

# judge-vs-judge over everything both scored
if len(judges) == 2:
    (na, ja), (nb, jb) = judges.items()
    both = set(ja) & set(jb)
    same = sum(1 for k in both if ja[k]["verdict"] == jb[k]["verdict"])
    print(f"\n{na} vs {nb} over {len(both)} shared samples: {same} agree ({100*same/max(len(both),1):.0f}%)")
    x = collections.Counter((ja[k]["verdict"], jb[k]["verdict"]) for k in both if ja[k]["verdict"] != jb[k]["verdict"])
    print(f"  top disagreements ({na} -> {nb}):")
    for (a, b), c in x.most_common(8): print(f"    {a:14s} -> {b:14s} {c:4d}")

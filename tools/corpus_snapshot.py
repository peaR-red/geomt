import argparse, glob, json, os, sys, time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from geomt.validate import validate
import run_corpus


def snap(path, corpus, seed, attempts=48):
    t0 = time.time()
    try:
        v = validate(path, search_paths=[corpus], seed=seed, attempts=attempts)
        errs = sorted({d.code for d in v.diags.errors})
        out = dict(verdict="VALID" if not errs else "+".join(errs),
                   asserts={r.name: r.status for r in v.assertions},
                   dof=[(b[1].dof, b[1].choices.n_types if b[1].choices else None) for b in v.branches])
    except Exception as e:
        out = dict(verdict=f"CRASH:{type(e).__name__}", asserts={}, dof=None)
    out["time"] = round(time.time() - t0, 2)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?")
    ap.add_argument("--tier", default="regression", choices=("regression", "stress", "all"))
    ap.add_argument("--seeds", type=int, nargs="*", default=[0])
    ap.add_argument("--only", default="")
    ap.add_argument("--diff", nargs=2, metavar=("OLD", "NEW"))
    a = ap.parse_args(argv)
    if a.diff:
        old, new = (json.load(open(p)) for p in a.diff)
        to = tn = 0.0
        for k in sorted(set(old) & set(new)):
            o, n = old[k], new[k]
            to, tn = to + o["time"], tn + n["time"]
            ch = [f"{f}: {o[f]} -> {n[f]}" for f in ("verdict", "asserts", "dof") if o[f] != n[f]]
            if ch:
                print(f"CHANGED  {k:50s} {'; '.join(ch)}")
        for k in sorted(set(old) ^ set(new)):
            print(f"ONLY IN {'old' if k in old else 'new'}: {k}")
        slow = sorted(((new[k]["time"] / max(old[k]["time"], 0.05), k) for k in set(old) & set(new) if old[k]["time"] > 2))
        print(f"total time {to:.1f}s -> {tn:.1f}s  ({to / max(tn, 1e-9):.2f}x)")
        for r, k in slow[:5] + slow[-3:]:
            print(f"   {k:50s} {old[k]['time']:6.1f}s -> {new[k]['time']:6.1f}s  ({1 / r:.2f}x)")
        return 0
    res = {}
    tiers = ("regression", "stress") if a.tier == "all" else (a.tier,)
    for t in tiers:
        d = os.path.join(ROOT, "tests", "corpus", t)
        for f in sorted(glob.glob(os.path.join(d, "[0-9]*.gmt"))):
            if a.only in os.path.basename(f):
                for s in a.seeds:
                    res[f"{t}/{os.path.basename(f)}@{s}"] = snap(f, d, s)
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True)
    print(f"{len(res)} programs, {sum(r['time'] for r in res.values()):.1f}s -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

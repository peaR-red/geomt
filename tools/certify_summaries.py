import argparse, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from geomt import summaries as SUM
from geomt.certify import stdlib_methods, certify


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    el, methods, _ = stdlib_methods()
    found = {m.summary.fingerprint for m in methods}
    bad = 0
    for fp, sm in SUM.REGISTRY.items():
        if fp not in found:
            print(f"MISSING  {sm.name}: no stdlib body has fingerprint {fp} (the body changed?)")
            bad += 1
    for md in methods:
        ok, rep = certify(el, md, a.samples, a.seed)
        bad += not ok
        print(("OK      " if ok else "FAILED  ") + md.name, {k: v for k, v in rep.items() if k not in ("method",)})
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

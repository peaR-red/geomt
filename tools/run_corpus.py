import argparse, glob, os, re, sys, time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from geomt.validate import validate

CORPUS = os.path.join(ROOT, "tests", "corpus")
TIERS = ("regression", "stress")


def _header(path, key):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.startswith("//"):
                break
            m = re.match(rf"//\s*{key}:\s*(.*\S)", line)
            if m:
                return m.group(1)
    return None


def expected(path):
    e = _header(path, "expect")
    return e.split()[0].split("|") if e else None


def expected_assertions(path):
    a = _header(path, "assert")
    return dict(p.strip().split("=") for p in a.split(",")) if a else {}


def check(path, corpus, seed, attempts, summaries=True):
    v = validate(path, search_paths=[corpus], seed=seed, attempts=attempts, summaries=summaries)
    errs = sorted({d.code for d in v.diags.errors})
    return ("VALID" if not errs else "+".join(errs)), {r.name: r.status for r in v.assertions}


def verdict(path, corpus, seed, attempts, summaries=True):
    return check(path, corpus, seed, attempts, summaries)[0]


def matches(exp, got):
    return any((got == "VALID") if e == "VALID" else (e in got.split("+")) for e in exp)


def run_dir(corpus, seeds, attempts, only, summaries, compare):
    bad = tot = 0
    for f in sorted(glob.glob(os.path.join(corpus, "[0-9]*.gmt"))):
        name = os.path.basename(f)
        if only not in name:
            continue
        exp, expa = expected(f), expected_assertions(f)
        for s in seeds:
            t1 = time.time()
            try:
                got, amap = check(f, corpus, s, attempts, summaries)
                other = check(f, corpus, s, attempts, not summaries)[0] if compare else None
            except Exception as e:                       # a crash is always a failure
                got, amap, other = f"CRASH:{type(e).__name__}:{str(e)[:60]}", {}, None
            tot += 1
            problems = []
            if exp is None or not matches(exp, got):
                problems.append(f"expect {'|'.join(exp or ['?'])} got {got}")
            for n, st in expa.items():
                if amap.get(n) != st:
                    problems.append(f"assertion {n}: expect {st} got {amap.get(n)}")
            if compare and other is not None and (other == "VALID") != (got == "VALID"):
                problems.append(f"summaries on/off disagree: {got} vs {other}")
            if problems:
                bad += 1
                print(f"MISMATCH {name:45s} {'; '.join(problems)}  seed={s}")
            dt = time.time() - t1
            if dt > 5:
                print(f"slow     {name:45s} {dt:.1f}s seed={s}")
    return tot, bad


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus", nargs="?", default=CORPUS, help="corpus root (with regression/ and stress/) or one tier directory")
    ap.add_argument("--tier", default="regression", choices=("regression", "stress", "all"))
    ap.add_argument("--seeds", type=int, nargs="*", default=[0])
    ap.add_argument("--attempts", type=int, default=48)
    ap.add_argument("--only", default="")
    ap.add_argument("--no-summaries", action="store_true")
    ap.add_argument("--compare-summaries", action="store_true")
    a = ap.parse_args(argv)
    tiers = [(t, os.path.join(a.corpus, t)) for t in (TIERS if a.tier == "all" else (a.tier,))]
    if not os.path.isdir(tiers[0][1]):
        tiers = [("corpus", a.corpus)]
    t0, total, bad = time.time(), 0, 0
    for name, d in tiers:
        print(f"== {name}: {d}")
        tot, b = run_dir(d, a.seeds, a.attempts, a.only, not a.no_summaries, a.compare_summaries)
        print(f"== {name}: {tot - b}/{tot} ok")
        total, bad = total + tot, bad + b
        if b and name == "regression" and len(tiers) > 1:
            print("== stress tier skipped: the regression tier must pass completely first")
            break
    print(f"{total - bad}/{total} ok, {time.time() - t0:.1f}s")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

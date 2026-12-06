import numpy as np

EPS_BIG, EPS_SMALL = 1e-2, 1e-3
DETECT = 1e2
STEPS = (0.1, 0.05, 0.02)
TRIES = 3
REPLACE_TRIES = 8
MAX_POINTS = 26
EXACT = ("inc", "col", "eqdist", "eqangle")
LOOSE = 1e3


def _loose_keys(keyer, x, k=LOOSE):
    from . import facts as F
    old = F.FACT_EPS, F.ANGLE_EPS
    F.FACT_EPS, F.ANGLE_EPS = old[0] * k, old[1] * k
    try:
        return keyer(x)
    finally:
        F.FACT_EPS, F.ANGLE_EPS = old


def _exact(keys):
    return {k for k in keys if k[0] in EXACT}


def _same_chamber(sx, sg):
    a, b = np.frombuffer(sx, np.uint8), np.frombuffer(sg, np.uint8)
    return len(a) == len(b) and bool(np.all((a == 0) | (a == b)))


def genericize(ctx, s, pool, sols, fsets, to_sol, keyer):
    from .discover import signature
    from .paths import _correct, _gap, _project
    from .realize import _scale_o, _stretched, _verify
    found = []
    vis = [o for o in ctx.objs if not o.hidden]
    if sum(1 for o in vis if o.kind == "point") > MAX_POINTS or len(pool) < 2:
        return found
    rng = np.random.default_rng(0x5EED + len(pool))
    for i, x in enumerate(list(pool)):
        if len(x) != s.n:
            continue
        _, _, N = _project(s, x, True)
        if N.shape[1] == 0:
            continue
        size = max(_scale_o(vis, ctx.off, np.asarray(x, float)), 1e-9)
        have = _exact(_loose_keys(keyer, sols[i], DETECT))

        def step(h):
            g = N @ rng.normal(size=N.shape[1])
            g /= max(float(np.linalg.norm(g)), 1e-12)
            return _correct(s, np.asarray(x, float) + h * size * g, True)

        lost = None
        for eps in (EPS_BIG, EPS_SMALL):
            lost_e, ok = set(), False
            for _ in range(2):
                for _ in range(TRIES):
                    xp, ok1 = step(eps)
                    if ok1:
                        break
                if not ok1:
                    continue
                ok = True
                lost_e |= have - _loose_keys(keyer, to_sol(xp), DETECT)
                if lost_e:
                    break
            if not ok:
                lost = None
                break
            lost = lost_e if lost is None else lost & lost_e
            if not lost:
                break
        if not lost:
            continue
        gap0, sig0, done = _gap(ctx, x), signature(ctx, x), False
        for h in STEPS:
            for _ in range(REPLACE_TRIES):
                xg, ok = step(h)
                if not ok:
                    continue
                xv = np.array(xg, float)
                iss, und = _verify(ctx, s, xv, True)
                if iss or und or _stretched(ctx, xv):
                    continue
                seg = _gap(ctx, x, xv)
                if gap0 and seg and seg[0] < 0.5 * gap0[0]:
                    continue
                if not _same_chamber(sig0, signature(ctx, xv)):
                    continue
                ks = keyer(to_sol(xv))
                if lost & ks or lost & _loose_keys(keyer, to_sol(xv)):
                    continue
                pool[i], sols[i], fsets[i] = xv, to_sol(xv), ks
                done = True
                break
            if done:
                break
        found.append([i, len(lost), "replaced" if done else "kept"])
    drop = [f for f in found if f[2] == "kept"]
    if drop and len(pool) - len(drop) >= 2:
        for f in sorted(drop, reverse=True):
            del pool[f[0]], sols[f[0]], fsets[f[0]]
            f[2] = "dropped"
    return [tuple(f) for f in found]

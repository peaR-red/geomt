import math
from dataclasses import dataclass, field

import numpy as np

from .realize import _line_embs, _mirror, _scale_o

WALL = 2e-4
MAX_STEPS = 400
TOL = 1e-7


@dataclass
class PathResult:
    status: str
    steps: int = 0
    progress: float = 0.0
    wall: tuple = None
    x: object = None


def _visible_points(ctx, n):
    w = np.zeros(n)
    for o in ctx.objs:
        if o.kind == "point" and not o.hidden:
            i = ctx.off[o.id]
            if i + 2 <= n:
                w[i:i + 2] = 1.0
    return w


def _diffs(ctx, x):
    n, out = len(x), []
    A, B = ctx.pp
    if len(A):
        m = (A + 2 <= n) & (B + 2 <= n)
        if m.any():
            a, b = A[m], B[m]
            out.append((a, b, np.stack([x[a] - x[b], x[a + 1] - x[b + 1]], 1)))
    A, B = ctx.cp
    if len(A):
        m = (A + 3 <= n) & (B + 3 <= n)
        if m.any():
            a, b = A[m], B[m]
            out.append((a, b, np.stack([x[a] - x[b], x[a + 1] - x[b + 1], x[a + 2] - x[b + 2]], 1)))
    A, B = ctx.lp
    if len(A):
        m = (A + 2 <= n) & (B + 2 <= n)
        if m.any():
            a, b = A[m], B[m]
            X = x[None, :]
            out.append((a, b, _line_embs(X, a)[0] - _line_embs(X, b)[0]))
    return out


def _gap(ctx, x0, x1=None):
    byoff = {ctx.off[o.id]: o for o in ctx.objs}
    best = None
    D1 = _diffs(ctx, x1) if x1 is not None else None
    for k, (a, b, v0) in enumerate(_diffs(ctx, x0)):
        if D1 is None:
            d = np.linalg.norm(v0, axis=1)
        else:
            w = D1[k][2] - v0
            ww = (w * w).sum(1)
            t = np.clip(-(v0 * w).sum(1) / np.where(ww > 1e-300, ww, 1.0), 0.0, 1.0)
            d = np.linalg.norm(v0 + t[:, None] * w, axis=1)
        i = int(np.argmin(d))
        if best is None or d[i] < best[0]:
            best = (float(d[i]), byoff[int(a[i])].name, byoff[int(b[i])].name)
    return best


def _project(s, x, spin):
    r, J = s.ev(x, True, 0.0, spin, 0.0)
    if J.shape[0]:
        _, sv, Vt = np.linalg.svd(J, full_matrices=True)
        rank = int((sv > 1e-9 * max(sv[0], 1e-12)).sum()) if sv.size else 0
        N = Vt[rank:].T
    else:
        N = np.eye(len(x))
    return r, J, N


def _correct(s, x, spin, tol=1e-11, iters=10):
    for _ in range(iters):
        r, J = s.ev(x, True, 0.0, spin, 0.0)
        if len(r) == 0 or float(np.max(np.abs(r))) < tol:
            return x, True
        x = x + np.linalg.lstsq(J, -r, rcond=1e-12)[0]
    r = s.ev(x, False, 0.0, spin, 0.0)[0]
    return x, bool(len(r) == 0 or float(np.max(np.abs(r))) < 1e-9)


def track(ctx, s, xa, xb, spin=True, max_steps=MAX_STEPS, via=None):
    n = s.n
    W = _visible_points(ctx, n)
    vis = [o for o in ctx.objs if not o.hidden]
    size = max(_scale_o(vis, ctx.off, np.asarray(xa, float)), 1e-9)
    x = np.array(xa, float)
    legs = [np.array(v, float) for v in (via or [])] + [np.array(xb, float)]
    d_first = float(np.linalg.norm(W * (x - legs[0])))
    steps, wall = 0, None
    for leg, y in enumerate(legs):
        last = leg == len(legs) - 1
        h = 0.05 * size
        sep = _gap(ctx, x)
        sep0 = sep[0] if sep else math.inf
        d = float(np.linalg.norm(W * (x - y)))
        while steps < max_steps:
            steps += 1
            if d < TOL * size:
                break
            r, J, N = _project(s, x, spin)
            g = W * W * (x - y)
            pg = N @ (N.T @ g) if N.shape[1] else np.zeros(n)
            gn = float(np.linalg.norm(pg))
            if gn < 1e-8 * max(d, 1e-12):
                return PathResult("stuck", steps, 1 - d / max(d_first, 1e-12), None, x)
            accepted = False
            for _ in range(30):
                hh = min(h, d)
                xp, ok = _correct(s, x - hh * pg / gn, spin)
                dn = float(np.linalg.norm(W * (xp - y)))
                if ok and dn < d - 1e-3 * hh and float(np.linalg.norm(xp - x)) < 3 * hh + 1e-12:
                    cg = _gap(ctx, x, xp)
                    cp = _gap(ctx, xp)
                    gap = min(cg[0], cp[0]) if cg and cp else math.inf
                    if gap > 0.5 * sep0:
                        accepted = True
                        break
                    if gap < WALL * size:
                        who = cg if cg and cg[0] <= (cp[0] if cp else math.inf) else cp
                        return PathResult("blocked", steps, 1 - dn / max(d_first, 1e-12), (who[1], who[2]), xp)
                h *= 0.5
                if h < 1e-9 * size:
                    break
            if not accepted:
                cp = _gap(ctx, x)
                if cp is not None and cp[0] < 4 * WALL * size:
                    return PathResult("blocked", steps, 1 - d / max(d_first, 1e-12), (cp[1], cp[2]), x)
                return PathResult("stuck", steps, 1 - d / max(d_first, 1e-12), None, x)
            x, d = xp, dn
            cp = _gap(ctx, x)
            sep0 = cp[0] if cp else math.inf
            h = min(h * 1.6, 0.1 * size)
        else:
            return PathResult("stuck", steps, 1 - d / max(d_first, 1e-12), None, x)
    return PathResult("connected", steps, 1.0, None, x)


def connect(ctx, s, xa, xb, spin=True, max_steps=MAX_STEPS):
    best = None
    for y in (xb, _mirror(ctx.objs, ctx.off, xb)):
        r = track(ctx, s, xa, y, spin, max_steps)
        if r.status == "connected":
            return r
        if best is None or (r.status == "blocked", r.progress) > (best.status == "blocked", best.progress):
            best = r
    return best


@dataclass
class PathReport:
    within: list = field(default_factory=list)
    between: list = field(default_factory=list)
    families: int = 0
    tracked: int = 0
    unjoined: list = field(default_factory=list)


def analyze_paths(res, budget=60, max_steps=MAX_STEPS):
    ch = res.choices
    if ch is None or not getattr(res, "pool", None) or res.analysis is None or not ch.groups:
        return None
    ctx, s, _ = res.analysis
    pool = res.pool
    rep = PathReport()
    n = 0
    W = _visible_points(ctx, s.n)
    dist = lambda i, j: float(min(np.linalg.norm(W * (pool[i] - pool[j])),
                                  np.linalg.norm(W * (_mirror(ctx.objs, ctx.off, pool[j]) - pool[i]))))
    for t, g in enumerate(ch.groups):
        joined, pending, last = [g[0]], list(g[1:]), {}
        for _ in range(2):
            for j in list(pending):
                for c in sorted(joined, key=lambda c: dist(c, j))[:3]:
                    if n >= budget:
                        break
                    n += 1
                    r = connect(ctx, s, pool[c], pool[j], max_steps=max_steps)
                    last[j] = r
                    if r.status == "connected":
                        joined.append(j)
                        pending.remove(j)
                        break
        for j in pending:
            rep.unjoined.append((t, j, last.get(j)))
        rep.within.append((t, len(g), len(joined), pending[0] if pending else None))
    for a in range(len(ch.groups)):
        for b in range(a + 1, len(ch.groups)):
            if n >= budget:
                break
            n += 1
            r = connect(ctx, s, pool[ch.groups[a][0]], pool[ch.groups[b][0]], max_steps=max_steps)
            rep.between.append((a, b, r))
    parent = list(range(len(ch.groups)))
    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for a, b, r in rep.between:
        if r.status == "connected":
            parent[find(a)] = find(b)
    rep.families = len({find(i) for i in range(len(ch.groups))})
    rep.tracked = n
    return rep

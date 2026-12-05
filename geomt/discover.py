from __future__ import annotations
import itertools, math

import numpy as np

from . import realize as R
from .realize import SIZE

DEBUG = False
DISC_FLIPS = 8
DISC_KEEP = 10
DISC_PER_STAGE = 4


def _vis_points(ctx, n):
    return [o for o in ctx.objs if o.kind == "point" and not o.hidden and ctx.off[o.id] + 2 <= n]


_TRIPLES = {}
TRIPLE_CACHE_MAX = 140


def _triples(n):
    t = _TRIPLES.get(n)
    if t is None:
        t = np.fromiter(itertools.chain.from_iterable(itertools.combinations(range(n), 3)), np.intp).reshape(-1, 3)
        if n <= TRIPLE_CACHE_MAX:
            _TRIPLES[n] = t
    return t


def signature(ctx, x, pts=None):
    pts = pts if pts is not None else _vis_points(ctx, len(x))
    if len(pts) < 3:
        return b""
    idx = np.fromiter((ctx.off[o.id] for o in pts), np.intp, len(pts))
    P = np.stack([x[idx], x[idx + 1]], 1)
    ext = max(1e-9, float(np.abs(P - P.mean(axis=0)).max()))
    i, j, k = _triples(len(P)).T
    c = (P[j, 0] - P[i, 0]) * (P[k, 1] - P[i, 1]) - (P[j, 1] - P[i, 1]) * (P[k, 0] - P[i, 0])
    th = 1e-7 * ext * ext
    return np.where(c > th, 1, np.where(c < -th, 2, 0)).astype(np.uint8).tobytes()


def signature_py(ctx, x, pts=None):
    pts = pts if pts is not None else _vis_points(ctx, len(x))
    if len(pts) < 3:
        return b""
    P = np.array([[x[ctx.off[o.id]], x[ctx.off[o.id] + 1]] for o in pts])
    ext = max(1e-9, float(np.abs(P - P.mean(axis=0)).max()))
    out = bytearray()
    for i, j, k in itertools.combinations(range(len(P)), 3):
        c = (P[j, 0] - P[i, 0]) * (P[k, 1] - P[i, 1]) - (P[j, 1] - P[i, 1]) * (P[k, 0] - P[i, 0])
        out.append(1 if c > 1e-7 * ext * ext else 2 if c < -1e-7 * ext * ext else 0)
    return bytes(out)


def _canon(sig):
    flip = sig.translate(bytes.maketrans(b"\x01\x02", b"\x02\x01"))
    return min(sig, flip)


def _reflect(P, A, B):
    d = B - A
    n = float(d @ d)
    if n < 1e-18:
        return None
    t = float((P - A) @ d) / n
    return 2 * (A + t * d) - P


def _flips(ctx, j, pool_j, rng, born_only=True):
    s = ctx.system(j)
    n = s.n
    if not pool_j or len(pool_j[0]) != n:
        return []
    pts = _vis_points(ctx, n)
    if len(pts) < 4:
        return []
    born = [o for o in pts if ctx.ostage[ctx.objs.index(o)] == j]
    movers = born if born_only else pts
    if not movers:
        return []
    seen = {_canon(signature(ctx, x, pts)) for x in pool_j}
    found = []
    for att in range(DISC_FLIPS):
        ctx.check_time()
        base = pool_j[int(rng.integers(len(pool_j)))]
        pt = movers[int(rng.integers(len(movers)))]
        i = ctx.off[pt.id]
        others = [o for o in pts if o is not pt]
        if len(others) < 2:
            break
        if rng.random() < 0.8:
            a, b = rng.choice(len(others), 2, replace=False)
            A = base[ctx.off[others[a].id]:ctx.off[others[a].id] + 2]
            B = base[ctx.off[others[b].id]:ctx.off[others[b].id] + 2]
            q = _reflect(base[i:i + 2], A, B)
        else:
            A = base[ctx.off[others[int(rng.integers(len(others)))].id]:][:2]
            q = 2 * A - base[i:i + 2]
        if q is None:
            continue
        x0 = base.copy()
        x0[i:i + 2] = q
        x, m, sp = R._try(ctx, j, x0, R.TIERS[att % 3], 0.0)
        if m >= 1e-6:
            continue
        sg = _canon(signature(ctx, x, pts))
        if sg in seen:
            continue
        iss, und = R._verify(ctx, s, x, sp)
        if iss or und or R._stretched(ctx, x):
            continue
        seen.add(sg)
        found.append(x)
        if len(found) >= DISC_PER_STAGE:
            break
    return found


def discover(ctx, stages, stage_pools, final, rng, attempts=24, keep=DISC_KEEP, budget=None):
    if len(stages) < 2 or not final:
        return [], 0
    seen = {_canon(signature(ctx, x)) for x in final}
    carried, made = [], 0
    budget = budget if budget is not None else 10 ** 9
    for idx, k in enumerate(stages):
        if carried:
            carried, _, _, tr = R._stage_solve(ctx, k, carried, max(attempts, 24), max(len(carried), 1))
            made += tr
        pool_k = stage_pools.get(k)
        if pool_k and idx < len(stages) - 1 and made < budget:
            new = _flips(ctx, k, pool_k, rng)
            made += DISC_FLIPS
            carried = (carried + new)[: keep] if new else carried
        if DEBUG:
            print(f"  discover stage {k}: carried {len(carried)} made {made}", file=__import__("sys").stderr)
        if made >= budget and not carried:
            break
    if not carried:
        return [], made
    out = []
    for x in carried:
        sg = _canon(signature(ctx, x))
        if sg in seen or R._stretched(ctx, x) or any(R._same_cfg(ctx, x, y) for y in list(final) + out):
            continue
        seen.add(sg)
        out.append(x)
    return out, made


ORD_RUNS = 40
ORD_ITERS = 80
ORD_MU = 0.02
ORD_EXTRA = 12
ORD_STALL = 20
ORD_JIT = (0.0, 0.15, 0.4)  


def _order_specs(off, order):
    out = []
    for a, b, c in zip(order, order[1:], order[2:]):
        ia, ib, ic = off[a], off[b], off[c]
        out += [(("d", ia, ib), ("d", ia, ic)), (("d", ib, ic), ("d", ia, ic))]
    return out


def _hinge_rows(specs, x, mu, jac):
    m = len(specs)
    r = np.zeros(m)
    J = np.zeros((m, len(x))) if jac else None
    for i, (a, b) in enumerate(specs):
        va, ga = R._evg(a, x)
        vb, gb = R._evg(b, x)
        d = va - vb + mu * max(1.0, abs(va), abs(vb))
        if d > 0:
            r[i] = d
            if jac:
                for k, w in R._comb(ga, 1.0, gb, -1.0).items():
                    J[i, k] = w
    return r, J


class OrderDiscovery:
    def __init__(self, ctx, s, pool, free_ids, spin=True, runs=None):
        self.ctx, self.s, self.pool, self.free_ids, self.spin = ctx, s, pool, free_ids, spin
        self.budget = runs if runs is not None else max(6, min(ORD_RUNS, int(6000 / max(s.n, 1))))
        self.runs = 0
        self.found = []

    def _attempt(self, x, order):
        ctx, s, spin = self.ctx, self.s, self.spin
        specs = _order_specs(ctx.off, order)
        n = s.n
        for jit in ORD_JIT:
            if self.runs >= self.budget:
                return None
            ctx.check_time()
            self.runs += 1
            z = R._jitter(ctx, x, jit) if jit else np.array(x, float)
            delta = min(0.05, 0.1 * ctx.min_sep(x))
            if not (delta > 0 and math.isfinite(delta)):
                delta = 0.01

            def ev(w, j, d=delta):
                r, J = s.ev(w, j, d, spin, 0.0)
                r2, J2 = _hinge_rows(specs, w, ORD_MU, j)
                return (np.concatenate([r, r2]), np.vstack([J, J2])) if j else (np.concatenate([r, r2]), None)
            z, c = R.lm(ev, z, np.arange(n), ORD_ITERS)
            if c > 1e-10:
                continue
            ev0 = lambda w, j: s.ev(w, j, 0.0, spin, R.HIDDEN_GAP)
            z, c = R.lm(ev0, z, np.arange(n), 60)
            if s.eq_max(z, spin) >= 1e-9:
                continue
            iss, und = R._verify(ctx, s, z, spin)
            if iss or und:
                continue
            if any(R._same_cfg(ctx, z, y) for y in self.pool):
                continue
            return z
        return None

    def run(self):
        from .choices import find_lines
        ctx, pool = self.ctx, self.pool
        sep = R._Separator(ctx, self.s, pool, self.spin)
        lines, _, order_of = find_lines(ctx.objs, ctx.off, pool, self.free_ids, sep, sep.determined)
        if not lines:
            return []
        sig = lambda x: tuple(order_of(l.ids, x) for l in lines)
        known = {tuple(l.orders[j] for l in lines) for j in range(len(pool))}
        queue, seen = [], set()
        for j, x in enumerate(pool):
            sg = tuple(l.orders[j] for l in lines)
            if sg not in seen:
                seen.add(sg)
                queue.append((x, sg))
        
        rank = sorted(range(len(lines)), key=lambda i: len({o for o in lines[i].orders}) == 1)

        def targets(sg):
            return [(li, alt) for li in rank for alt in lines[li].alternatives(sg[li])]
        todo = [targets(sg) for _, sg in queue]
        tried, new, last, turn = set(), [], 0, 0
        while len(new) < ORD_EXTRA and self.runs < min(self.budget, last + ORD_STALL):
            live = [k for k, t in enumerate(todo) if t]
            if not live:
                break
            k = live[turn % len(live)]
            turn += 1
            x, sg = queue[k]
            li, alt = todo[k].pop(0)
            if (sg, li, alt) in tried:
                continue
            tried.add((sg, li, alt))
            z = self._attempt(x, alt)
            if z is None:
                continue
            actual = sig(z)
            if None in actual or actual in known:
                continue
            known.add(actual)
            new.append(z)
            last = self.runs
            self.found.append((alt, actual))
            queue.append((z, actual))
            todo.append(targets(actual))
        return new

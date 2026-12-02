from __future__ import annotations
import numpy as np

from .errors import Diagnostics
from .elaborate import analyze
from . import realize as R
from . import summaries as SUM
from .validate import stage_maps, branches_of


def stdlib_methods(names=("basic",)):
    import os, tempfile
    d = Diagnostics()
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "m.gmt")
        open(p, "w").write("import: " + ", ".join(names) + "\n")
        prog, _ = analyze(p, d, (), summaries=False)
    return prog.elab, [m for m in prog.elab.methods.values() if m.summary is not None], d


def certify(el, md, samples=24, seed=11, tol=1e-9):
    sm = md.summary
    rep = {"method": md.name, "fingerprint": sm.fingerprint}
    el.use_summaries = False
    sa = el.standalone(md)
    ostage, cstage = stage_maps(sa)
    branches, _ = branches_of(sa, cstage)
    P, O = sa.params, sa.outs
    vis = P + O
    nv = sum(R.SIZE[o.kind] for o in vis)
    summ_lits = SUM.apply(sm, P, O, "cert")
    
    worst, body_dof, total = 0.0, None, 0
    for bi, (desc, lits) in enumerate(branches):
        res = R.solve_branch(sa.objects, ostage, lits, seed, 200, samples, False)
        if res.status != "ok":
            rep["error"] = f"body is not realizable ({res.status})"
            return False, rep
        body_dof = res.dof if body_dof is None else max(body_dof, res.dof)
        ctx = R.Ctx(vis, [0] * len(vis), [(l, 0) for l in summ_lits], 0, None)
        s = ctx.system(0)
        for x in res.samples:
            r, _ = s.ev(np.array(x[:nv], float), False, 0.0, False)
            worst = max(worst, float(np.max(np.abs(r))) / max(1.0, float(np.max(np.abs(x[:nv])))))
            total += 1
    rep["body_samples"], rep["worst_residual"] = total, worst
    
    vl = [(l, 0) for l in summ_lits]
    sres = R.solve_branch(vis, [0] * len(vis), vl, seed, 200, samples, False)
    rep["body_dof"], rep["summary_dof"] = body_dof, sres.dof
    if sres.status != "ok":
        rep["error"] = f"summary is not realizable ({sres.status})"
        return False, rep
    
    from .ir import Shadow
    shadow = Shadow(f"{md.name}#cert", md.name, 0, list(vis), sa.objects[len(vis):], sa.clauses)
    ctx = R.Ctx(vis, [0] * len(vis), vl, seed, None)
    plan = R._Lift(ctx, shadow, seed)
    lifted = 0
    for x in sres.samples:
        if plan.solve(ctx, np.array(x[:nv], float), None) is not None:
            lifted += 1
    rep["summary_samples"], rep["lifted"] = len(sres.samples), lifted
    ok = worst < tol and body_dof == sres.dof and lifted == len(sres.samples) and total > 0
    rep["ok"] = ok
    return ok, rep

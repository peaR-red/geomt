from __future__ import annotations
from dataclasses import dataclass, field

MAX_BRANCHES = 8


@dataclass
class MethodCheck:
    name: str
    signature: str
    status: str = "skipped"          
    branches: int = 0
    branches_ok: int = 0
    conditions: int = 0              
    involved: list = field(default_factory=list)     
    out_free: int = 0                
    outs: list = field(default_factory=list)
    detail: list = field(default_factory=list)
    attempts: int = 0


def check_methods(program, diags, seed, attempts, deadline):
    from .validate import stage_maps, branches_of, minimal_core
    from .realize import solve_branch, method_profile
    from .ir import show_lit
    el = getattr(program, "elab", None)
    out = []
    if el is None:
        return out
    for md in program.defined:
        mc = MethodCheck(md.name, md.signature())
        out.append(mc)
        if md.poisoned:
            mc.detail.append("not checked: the definition has errors")
            continue
        for use in ([True, False] if el.use_summaries else [False]):
            saved, el.use_summaries = el.use_summaries, use      
            try:
                sa = el.standalone(md)
            finally:
                el.use_summaries = saved
            ostage, cstage = stage_maps(sa)
            branches, truncated = branches_of(sa, cstage)
            branches = branches[:MAX_BRANCHES]
            mc.branches = len(branches)
            results = []
            for bi, (desc, lits) in enumerate(branches):
                res = solve_branch(sa.objects, ostage, lits, seed + 4000 + 100 * bi, min(attempts, 32),
                                   deadline=deadline, shadows=sa.shadows)
                mc.attempts += res.attempts
                results.append((desc, lits, res))
            if not any(r[2].status == "lift_failed" for r in results):
                break
        good = [r for r in results if r[2].status == "ok"]
        mc.branches_ok = len(good)
        if good:
            mc.status = "ok"
            _, lits, res = good[0]
            if res.analysis is not None:
                ctx, s, x = res.analysis
                pin, pout = [o.id for o in sa.params], [o.id for o in sa.outs]
                cond, inv, free = method_profile(ctx, s, x, pin, pout)
                names = {o.id: o.name for o in sa.params}
                mc.conditions, mc.involved, mc.out_free = cond, [names[i] for i in inv], free
                mc.outs = [o.name for o in sa.outs]
                if cond:
                    diags.info("I320", f"`.{md.name}` constrains its own arguments: its body imposes {cond} "
                                       f"independent condition(s) on ({', '.join(mc.involved)})", md.span,
                               ["callers must pass arguments that satisfy them, otherwise the call site "
                                "is reported as inconsistent (or as a forced degeneracy)"])
            if len(good) < len(results):
                mc.detail.append(f"{len(good)} of {len(results)} disjunctive branches are realizable")
            continue
        bad = results[0]
        for r in results:                              
            if r[2].status in ("inconsistent", "degenerate"):
                bad = r
                break
        desc, lits, res = bad
        if res.status == "timeout":
            mc.status = "undecided"
            diags.warning("W303", f"method `.{md.name}` could not be checked within the time limit", md.span, [])
            continue
        k = res.fail_stage
        rec = sa.records[k] if k is not None and k < len(sa.records) else None
        span = rec.span if rec and rec.span else md.span
        notes = []
        if rec is not None and k > 0:
            core, complete = minimal_core(sa, ostage, lits, k, seed + 4000, deadline)
            if core:
                notes.append("cannot hold together with " + ("these earlier statements" if complete
                                                              else "(a subset of) these earlier statements") + ":")
                notes += [f"  line {sa.records[c].span.line}: `{sa.records[c].text}`" for c in core if c > 0]
            elif any(st == k for _, st in lits):
                notes.append("this statement is unsatisfiable on its own")
        prefix = f"branch [{desc}]: " if len(branches) > 1 else ""
        if res.status == "degenerate":
            mc.status = "degenerate"
            mc.detail = list(res.issues[:4])
            diags.error("E304", prefix + f"method `.{md.name}` can only hold in a degenerate configuration: "
                                  + res.issues[0], span, [*res.issues[1:4], *notes,
                        "the arguments and outputs of a call are distinct objects, so every call would be rejected"])
        else:
            mc.status = "unsatisfiable"
            blame = [f"{show_lit(l)}   (residual {r:.2g})" for l, r in res.blame[:3]]
            mc.detail = blame
            diags.error("E303", prefix + f"method `.{md.name}` can never be satisfied: its body is inconsistent "
                                  f"({res.attempts} solver runs)", span,
                        notes + (["most violated at the best attempt:"] + ["  " + b for b in blame] if blame else []) +
                        ["this is numerical evidence, not a proof"])
    return out

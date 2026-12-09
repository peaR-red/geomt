# Changelog

One entry per version past v0.1.8 (from the initial Git commit), newest first. Each entry has a concise overview of each change and the relevant files that were added, modified, or removed.

---

## v0.1.9 (2)

### Overview

**Fixes**

- Zero-length scalars being treated as absolute (see `tests/corpus/stress/188_problem10_eight_concurrent_lines.gmt`).
- Genericity test at scale.
- The report lists *non-declared* consequences, but "declared" meant the literals only. Now it is their closure.

### Files

**Added** (4)

| File | What |
|---|---|
| `tests/corpus/regression/168_`, `169_`, `170_` | `.rad` point on its circle; transitive declared equalities; zero length is not absolute |
| `tests/corpus/stress/188_problem10_eight_concurrent_lines.gmt` | the full Problem 10 encoding |

**Modified** (7)

| File | Change |
|---|---|
| `geomt/elaborate.py` | `coerce`: a zero constant does not make a literal absolute |
| `geomt/facts.py` | `_scalar_key`, `_declared_closure`; `_declared_incidence` and `_declared_scalar_equalities` use it |
| `geomt/generic.py` | `_detect_scale`, `MAX_ACCIDENTAL`; the drop cap |
| `docs/FRAMEWORK.md`, `docs/ROADMAP.md`, `tests/corpus/*/MANIFEST.tsv` | notes; rows |

## v0.1.9 (1)

### Overview

**Fixes**

- Samples on a measure-zero sub-locus of their family. A sample is *special* when a fact that holds in it (to 1e-5 of the figure) disappears under a small deformation along the tangent space of the solution set, corrected back onto it, and it is replaced by a nearby generic one of the same family and dropped if none passes while two other samples remain.
- False E301 on a statement with several independent heavy calls. `_try` now looks at the Jacobian of a failed joint solve.
- Test harness note: the existing `_sample_facts` test passes a list where the fact function takes a dict of declared lines; it only works because that figure has no collinear triple.

**Additions**
- 18 new stress-tier corpus tests.

### Files

**Added** (19)

| File | What |
|---|---|
| `geomt/generic.py` | `genericize`: detection and replacement of special samples |
| `tests/corpus/stress/170_` ... `187_` | 18 Olympiad / classical programs (`171_` replaces an earlier draft of the same name) |

**Modified** (8)

| File | Change |
|---|---|
| `geomt/realize.py` | `_parts`, `_repair_parts`, call in `_try`; `to_sol` and the genericity pass in `_solve_branch`; `BranchResult.special` |
| `geomt/facts.py` | `keyer`, `analyze_facts(..., keys=)` |
| `geomt/report.py` | `genericity:` line |
| `docs/FRAMEWORK.md`, `docs/ROADMAP.md`, `tests/corpus/stress/MANIFEST.tsv`, `tests/corpus/stress/165_` | notes; rows 170-187; the header of 165 |

---

## v0.1.9

### Overview

**Changes**

- `discover.signature`, the pairwise fact sets of a sample (`facts._sample_keys`) and the circle/line searches are numpy over all points/triples instead of Python loops.
- `tools/corpus_snapshot.py --diff` also compares an md5 of the report (without the `Generated:` line and the absolute path); `--no-discovery`.

**Additions**

- Cyclic order on circles as a second invariant of connected families. Points forced onto a common circle cannot pass through each other, so their cyclic order (up to rotation and reflection) never changes within a family.
- Path tracking (`geomt/paths.py`, `geomt --paths`; `validate(..., paths=True)`). A predictor-corrector follower on the solutions tries to join the sampled realizations of one type, and the first samples of different types. Report section 7 gets a "path tracking" block when requested.

### Files

**Added** (3)

| File | What |
|---|---|
| `geomt/paths.py` | `track`, `connect`, `analyze_paths`, `PathReport` |
| `tests/test_v019.py` | 17 new tests |
| `tests/corpus/regression/167_cyclic_order_four_points.gmt` | four free points on a circle |

**Modified** (11)

| File | Change |
|---|---|
| `geomt/choices.py` | `LineOrder.kind`, `find_cycles`, `CycleSet`, `analyze_choices` over lines and circles (`MAX_CYCLE_POINTS` = 100) |
| `geomt/facts.py` | numpy fact keys, `per_sample`, intersection for forced facts |
| `geomt/discover.py` | vectorized `signature` (`_triples` cache) |
| `geomt/realize.py` | shared fact sets; `BranchResult.pool`, `.paths` |
| `geomt/report.py` | line/circle blocks, circle legends, path block |
| `geomt/validate.py` | `paths=` argument; `I310` note for circles |
| `geomt/cli.py` | `--paths` |
| `geomt/__init__.py` | version `0.1.9` |
| `tools/corpus_snapshot.py` | report hash, `--no-discovery` |
| `docs/FRAMEWORK.md`, `docs/ROADMAP.md` | sections 3.2e, 3.2f; the re-planned roadmap |
| `README.md`, `tests/corpus/regression/MANIFEST.tsv` | status line; row 167 |

---

## v0.1.8 (2)

### Overview

**Changes**

- Method self-checks (`check_methods`) ask for 3 realizations instead of 12.

**Fixes**

- `_stage_solve` skipped `_regrow` whenever any degenerate candidate had been met, although valid members existed, and the "stretched" last-resort members were not deduplicated, so copies of one figure filled the pool. The pool is now regrown regardless of degenerate hits and the last-resort members are distinct.
- An angle's vertex/end pair closer than `ANGLE_EPS` = 1e-5 of the figure is now *undefined* (the candidate is discarded, never `E302`).
- A hypothesis quoted as `H } => {C` (`assert A: { H } => { C }` on one line). Comments no longer leak into record text and a statement continued on later lines is joined.
- `I340` for a statement implied through a method call named the body literal's line; it now points at the call and quotes the call as written (no more `` `...` (in `.m`, called at ...`` with an unbalanced backtick).
- `all 1 sampled realizations` is now `the only sampled realization`.

### Files

**Added** (1)

| File | What |
|---|---|
| `tests/corpus/regression/166_assert_one_line_hypothesis.gmt` | `assert { H } => { C }` on one line, local and global |

**Modified** (8)

| File | Change |
|---|---|
| `geomt/ast.py` | `extent` on `Decl`, `TupleDecl`, `Constraint` (ignored by the method fingerprint) |
| `geomt/parser.py` | `statement()` stores the statement's extent (`end_stmt` remembers the last token) |
| `geomt/elaborate.py` | `stmt_text(node)` uses the extent |
| `geomt/realize.py` | `_fill` (distinct stretched members), regrow despite issues, `ANGLE_EPS` in `_issues` |
| `geomt/validate.py` | `_implied_statements` locates a method-body literal at its call; `_all(n)` |
| `geomt/methodcheck.py` | `METHOD_WANT` = 3 |
| `docs/FRAMEWORK.md`, `tests/corpus/regression/MANIFEST.tsv` | notes; row 166 |

---

## v0.1.8 (1)

### Overview

**Fixes**

- `I340` reported a whole statement when only a part was implied. The report now groups the engine's per-literal records by source atom: one report per atom, and "part of ... is implied" when it is only partial.
- Tautologies were reported as implied. They are now the new lint `W207` (not raised inside assertions) and never `I340`.
- The caret shrank to one character and the blame text was the first token. Spans now have an `end_line`; the caret underlines the first line and the blame text pinpoints to a more precise source of error.

**Additions**

- Implied inequalities.
- Blame names the call that produced a body literal.
- Forced betweenness is one ordered line in the realization section: `A, N, M, O, B are collinear, in this order` replaces the collinear-set line and its ten `lies between` lines (5 collinear points).
- `Implied:` line in the report summary (statements implied in whole / in part).

### Files

**Added** (8)

| File | What |
|---|---|
| `CHANGELOG.md` | this file |
| `tests/test_v0181.py` | 19 tests: I340 by atom, tautology vs `W207`, inequality probe, two-line atoms, call chain in blame, ordered facts |
| `tests/corpus/regression/144_implied_inequality_probe.gmt` | `< 120` after `< 90` is implied; the two `< 90` are not |
| `tests/corpus/regression/145_implied_not_under_disjunction.gmt` | a statement under `\|\|` is not reported |
| `tests/corpus/regression/146_implied_part_of_a_statement.gmt` | `l.points(A,B,P)`: reported once, as a part |
| `tests/corpus/regression/147_same_quantity_warning.gmt` | tautologies are `W207`, not `I340` |
| `tests/corpus/regression/148_blame_two_line_atom.gmt` | E301 blame for an atom that continues on the next line |
| `tests/corpus/regression/149_blame_names_the_call.gmt` | E301 blame says which `midpoint` call produced the body literal |

**Modified** (13)

| File | Change |
|---|---|
| `geomt/__init__.py`, `pyproject.toml` | version `0.1.8 (1)` |
| `geomt/errors.py` | `Span.end_line` and `Span.multiline` |
| `geomt/parser.py` | `extent()` keeps an atom that continues on a later line (it returned `None`) |
| `geomt/ir.py` | `via` on the six literal classes; `lit_origin()` |
| `geomt/elaborate.py` | `via` stamped where literals get their span; call stack carries the call's extent; lint `W207` (`_canon_expr`) |
| `geomt/realize.py` | `Implied` gets `kind`/`probed`/`full`; `_canon`, `_tautology`; `_probe_reverse` and the inequality part of `_implied`; `_arange`, pin cache, in-place LM damping |
| `geomt/validate.py` | `_implied_statements` groups by source atom (whole / part, inequality notes); `_lit_where` / `_span_text` handle multi-line atoms and name the call chain; blame span accepts multi-line atoms |
| `geomt/facts.py` | `_linear_order`; `merge_facts(order=...)`; `compact_lines` uses it |
| `geomt/report.py` | wide caret on the first line of a multi-line span; `Implied:` summary line |
| `FRAMEWORK.md` | sections on I340 (atoms, inequalities, W207), spans (`end_line`, `via`), realization facts (order), lint table |
| `ROADMAP.md` | revised as per implementation details |
| `tests/corpus/regression/MANIFEST.tsv` | rows for 144-149 (categories `implied`, `spans`) |
# GeoMT Roadmap

Status: **v0.1.9**:

- cyclic order of points forced onto a circle as a second invariant of connected families,
- path tracking on the solution manifold (`--paths`): numerical connectivity certificates and named walls,
- validation checks now slightly faster on the corpus with the same verdicts.

For information on specific snapshots, browse the entries here or in `CHANGELOG.md`.

---

## Done in v0.1.9
- [x] Minor optimization of the validation checks.
- [x] Cyclic order on circles (`choices.find_cycles`, `167_`).
- [x] Path tracking (`geomt/paths.py`, `geomt --paths`). The independent oracle the invariants lacked: 0 contradictions (a `connected` path between two types) on 361 type pairs of the corpus.
- [x] `tests/test_v019.py` (17 tests), corpus 167.

### Done in v0.1.9 (1)
- [x] Differential fuzz of the numpy rewrites against the loop versions over 1,400+ real and perturbed realizations; 18 new Olympiad/classical programs (`170_`-`187_`), seed sweep 0-7.
- [x] Special samples (`generic.py`): see CHANGELOG. Pre-existing since v0.1.0's pool regrowth; found through a refuted claim on IMO 2018 P1 reported "partial".
- [x] Split a statement's clauses into independent groups (they share only earlier objects) and solve them as sub-stages.

### Done in v0.1.9 (2)
- [x] Problem 10 (eight concurrent lines), E302 on every seed with a different coincidence (`188_`). Fixed in `elaborate.coerce`.
- [x] Genericity at scale (`generic._detect_scale`, drop cap): on the same figure nearly every sample was "special" through accidental equal-angle pairs of the relaxed tolerance (22 per sample at 20 points) and 8 of 10 samples, with them a whole configuration type, were dropped. See FRAMEWORK 3.2g.
- [x] Declared facts closed under their consequences (`facts._declared_closure`). FRAMEWORK 3.2h.

## Done in v0.1.8
- [x] Before each statement is imposed its equations are evaluated on the pool of the earlier statements; a statement that already holds on all of them is reported as info. Equalities only, objects born before the statement only, a summarized method call is judged as one unit, reported only if implied in every realizable branch; the statement is still imposed and marked `[implied by the statements above]` in section 6. Corpus 141-143; `tests/test_v018.py`.
- [x] `Rel.extent` / `Call.extent` / `Inc.extent` give the whole sub-expression; every literal has `span`; E301 puts its caret on the most violated sub-expression of the failing statement and its "most violated" list says where each literal was written (`<- file:line:col: \`text\``, also inside method bodies). Spans are kept out of the summary fingerprint (a field added to an AST node had silently switched the certified summaries off during development; `TestSpansDoNotChangeSemantics` guards it).
- [x] Equal distances / angles of one class are one chained statement (`A = B = C`), the triples of a line one `A, B, C, D are collinear`, several points of a curve one line; in the case table of configuration types one column per class. Only facts with the same classification and the same set of supporting realizations are chained, so every printed chain is a true statement.
- [x] Order discovery. Targets are unobserved orders (one adjacent transposition away), imposed as hinges on one line while the others stay free, starts round-robin over the known types, stall limit 20 runs. About 9% of the run time on the stress tier. `find_lines` was factored out of `analyze_choices` for it.
- [x] `lm` computes the Jacobian together with the first trial step and carries it to the next iteration (bitwise identical results; corpus snapshots equal).
- [x] Corpus: 141-143 regression (implied statements), 165 stress (see below); `tests/test_v018.py` (20 tests).
- [x] Some minor revisions:
  - `l.points(A,B,P)` with only `A ∈ l; B ∈ l` implied is reported once in part (the first draft printed "`l.points(A,B,P)` is implied ... holds in all 12 sampled realizations" twice, which is false for `P ∈ l`); the report summary has an `Implied:` line.
  - Implied inequalities. All samples satisfy it and `_probe_reverse` (the stage solved with the inequality reversed, from the 3 nearest realizations) finds no counter-example. `angle(A,B,C) < 120` after `< 90` is implied; `angle < 90` on a free triangle and `< 180` (a collinear triple reverses it) are not.
  - `W207`: both sides of `=`, `<=`, `>=` are the same quantity (`angle(A,B,C) = angle(C,B,A)`, `dist(A,B) = dist(B,A)`): true by definition, never `I340` (not raised inside assertions).
  - `Span.end_line` (an atom on two lines keeps its extent: wide caret on the first line, blame text `l.points(A,B, ...`; the first draft showed one character and `` `l` ``); literals carry `via` (the method calls that expanded them), so blame for a body literal says `(in `.midpoint`, called at main.gmt:3:8: ...)`.
  - In the realization section, forced betweenness of a collinear set is one ordered line (`A, N, M, O, B are collinear, in this order`; 5 points: 10 lines became 1). The case table is unchanged.
  - Corpus 144-149; `tests/test_v0181.py` (19 tests).

---

## Next: v0.1.10 (the rest of the v0.1.x work)
Validation engine and analysis, with no language changes.
- [ ] Classes instead of pairs in `analyze_facts`: an equal-angle group of g angles is still expanded into g(g-1)/2 pair facts (80k facts per sample at 35 points). Facts should be carried as equivalence classes through forced/partial classification and merged without ever listing the pairs. This is the real fix for large figures; the numpy work of v0.1.9 only moved the constant.
- [ ] Order discovery for *cyclic* orders (`OrderDiscovery` knows lines only), and joint transpositions for a rare type behind a wall that 80 LM iterations of hinges do not cross (t02's `B < W < O < D`).
- [ ] The tracker, as a tool: waypoints when a start is blocked (four free points on a circle with 12 attempts leave one sample of type 3 unjoined), joining of components inside a type, and use of the *walls* it names to aim discovery (a named wall is a place to cross).
- [ ] Per-statement status inside one assertion is evaluated individually; an `assert ... : { a; b }` whose parts hold only jointly is reported as a whole only. Dedicated `unit`-level case tables.
- [ ] More certified summaries and automatic elimination of "definitional" hidden lines/circles (a line through two points, a circle about a centre through a point) without a registry.
- [ ] W403 catches the coincidence of a scratch point with an argument; the general lint is "the output of a call has more degrees of freedom than its arguments leave" (the tangent-space test of `_Separator.determined` applied per call).
- [ ] Evaluator: a sparse normal-equation solve above ~150 variables, `_line_embs` per `x`, fewer LM attempts per stage through better seeds; target 100+ objects in a few seconds.
- [ ] Further invariants beyond triple orientation and the two orders: incidence of circles (tangency versus crossing), orientation of a circle's points. The tracker is the check on every new one.

## v0.2: language, API, QoL, and a first look at proofs
Not only language design: the proof engine and the exact check are prototyped here, so that the language is shaped by what they need.
- [ ] **A proper user's guide.** `FRAMEWORK.md` is a technical document and often cites internal routines without saying what the user sees. This guide wil be written from the user's side, but `FRAMEWORK.md` stays as the implementation reference.
- [ ] **Audit of imported methods in the user's file (`--check-imports`)**, and **per-method configuration types in the self-check** (a method whose output has several types is reported at its definition, not only through a program that uses it).
- [ ] **Proof-engine proof of concept** (`--prove`, `--deduce`): forward chaining over the facts the realizations already classify, with a handful of named rules (angle chasing, Thales, power of a point, similar triangles), every derived fact keeping its proof tree, checked against the numerical forced/partial classification (a rule may never derive a fact the samples refute). The goal is a small, working end-to-end path, not coverage.
- [ ] **Exact algebraic verification, proof of concept** for the smallest constructions (a polynomial encoding of incidence and distance relations; the check that a forced fact lies in the ideal), enough to see what the encoding needs from the language. The full Gröbner / resultant demo is v0.3.
- [ ] Variables and algebraic solving (find-the-length / find-the-angle): `var: x`, `dist(A,B) = x + 2`.
- [ ] If-then (`cond => cond`) as a *statement* and methods under `||`/`!` via explicit existential semantics. (`=>` already exists as the separator between the hypothesis block and the tested block of an `assert`; it is not a general operator.)
- [ ] Explicit non-degeneracy overrides (`allow coincide(A,B)`) for intentionally degenerate figures.
- [ ] Optional units `rad`, and directed angles as a library over undirected `angle`.
- [ ] Python-written modules (engine-linked), including fast built-ins for tangency / parallelism.
- [ ] Standard library growth: `parallel`, `bisector`, `tangent`, `circumcircle`, `foot`, `reflect`, `homothety`, then Elements Book I.3-I.10 on top of `elements.gmt` (each with its theorem as a `forced:` fact; doubles as a regression corpus).
- [ ] Bracket zip in `{}` (`point: {n,[k,l]} -> E; P`; see the TO-DO in `105_pmo27-1.gmt`).
- [ ] Shadow-free `-I` handling for hierarchical module names; `.gmt` extension check against other tools.
- [ ] Source-level formatter (`geomt fmt`) and editor syntax highlighting.

## v0.3: proving, deduction, certified results
- [x] Realization-derived fact analysis with forced/partial classification for incidence, collinearity, betweenness, equal lengths, and equal angles (v0.1.x).
- [ ] **Importable global assertions** (`E112` today), `use`-ing a forced global assertion as a rewrite rule for the proof engine, and a **status ladder** per assertion: conjecture with evidence → exact confirmation → proved.
- [ ] **Explicit Gröbner / resultant check demo over Q** for small systems, upgrading numerical fact and assertion evidence to certified results (builds on the v0.2 prototype).
- [ ] Forward-chaining deduction at scale: the rule library grows, proofs are searched (not only chained), every derived fact stores its proof tree.
- [ ] Proof checker: statement + proof script → verified/failed step with reasons.
- [ ] Algebraic back-end (Gröbner/Wu) as fallback with certificate output.

## v0.4: interactive replica (`--render`)
- [ ] Export realizations to HTML/SVG; draggable free points re-solve the dependent objects live (reuse DOF information).
- [ ] Display hidden construction steps toggled by method.
- [ ] Alternate branches of `||` as selectable configurations; the tracker's families are the natural "which configuration" switch.
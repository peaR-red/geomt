# GeoMT Roadmap

Status: **v0.1.8**:
- implied statements (`I340`, v0.1.8.1: by source atom, inequalities by a counter-example search, tautologies are `W207`),
- source spans on literals (E301 blame names the sub-expression),
- equalities chained in the realization section and the case table,
- order discovery (types behind walls in a shape parameter),
- `lm` reuse of the accepted trial's Jacobian.

---

## Done in v0.1.8
- [x] Before each statement is imposed its equations are evaluated on the pool of the earlier statements; a statement that already holds on all of them is reported as info. Equalities only, objects born before the statement only, a summarized method call is judged as one unit, reported only if implied in every realizable branch; the statement is still imposed and marked `[implied by the statements above]` in section 6. Corpus 141-143; `tests/test_v018.py`.
- [x] `Rel.extent` / `Call.extent` / `Inc.extent` give the whole sub-expression; every literal has `span`; E301 puts its caret on the most violated sub-expression of the failing statement and its "most violated" list says where each literal was written (`<- file:line:col: \`text\``, also inside method bodies). Spans are kept out of the summary fingerprint (a field added to an AST node had silently switched the certified summaries off during development; `TestSpansDoNotChangeSemantics` guards it).
- [x] Equal distances / angles of one class are one chained statement (`A = B = C`), the triples of a line one `A, B, C, D are collinear`, several points of a curve one line; in the case table of configuration types one column per class. Only facts with the same classification *and the same set of supporting realizations* are chained, so every printed chain is a true statement. Raw pairwise facts stay available (`BranchResult.facts`, `Choices.explained`). Euler line: 263 facts as 78 statements, 88 table columns as 20.
- [x] Order discovery. Targets are unobserved orders (one adjacent transposition away), imposed as hinges on one line while the others stay free, starts round-robin over the known types, stall limit 20 runs. About 9% of the run time on the stress tier. `find_lines` was factored out of `analyze_choices` for it.
- [x] `lm` computes the Jacobian together with the first trial step and carries it to the next iteration (bitwise identical results; corpus snapshots equal). Gain about 2%.
- [x] Corpus: 141-143 regression (implied statements), 165 stress (see below); `tests/test_v018.py` (20 tests).
- [x] Some minor revisions:
  - `l.points(A,B,P)` with only `A ∈ l; B ∈ l` implied is reported once in part (the first draft printed "`l.points(A,B,P)` is implied ... holds in all 12 sampled realizations" twice, which is false for `P ∈ l`); the report summary has an `Implied:` line.
  - Implied inequalities. All samples satisfy it and `_probe_reverse` (the stage solved with the inequality reversed, from the 3 nearest realizations) finds no counter-example. `angle(A,B,C) < 120` after `< 90` is implied; `angle < 90` on a free triangle and `< 180` (a collinear triple reverses it) are not.
  - `W207`: both sides of `=`, `<=`, `>=` are the same quantity (`angle(A,B,C) = angle(C,B,A)`, `dist(A,B) = dist(B,A)`): true by definition, never `I340` (not raised inside assertions).
  - `Span.end_line` (an atom on two lines keeps its extent: wide caret on the first line, blame text `l.points(A,B, ...`; the first draft showed one character and `` `l` ``); literals carry `via` (the method calls that expanded them), so blame for a body literal says `(in `.midpoint`, called at main.gmt:3:8: ...)`.
  - In the ralization section, forced betweenness of a collinear set is one ordered line (`A, N, M, O, B are collinear, in this order`; 5 points: 10 lines became 1). The case table is unchanged.
  - Corpus 144-149; `tests/test_v0181.py` (19 tests).

## Known limitation: false E301 on a statement with several heavy independent calls
`tests/corpus/stress/165_bisector_three_calls_in_one_statement.gmt` is valid and passes on seeds 0-4, 6; seeds 5 and 7 end in "unsatisfiable on its own" after 48 attempts, and `attempts=192` finds it. One `bisector` expansion is about 25 variables and is found at roughly one start in five; three of them in one statement need all three at once. The honest fix is staging inside a statement (the three calls share only earlier objects), which touches the record/stage bookkeeping used by blame, cores and `I340`; see Open after v0.1.8.

## Open after v0.1.8
- [ ] W403 catches the coincidence of a scratch point with an argument; the general lint is "the output of a call has more degrees of freedom than its arguments leave" (the tangent-space test of `_Separator.determined` applied per call). With it, `bisector` in `t03` would be reported before any assertion fails.
- [ ] The profile of G1 is now `_eq` self time (about 40%), the `lm` loop with its `solve`/`lstsq` calls (about 20%), `_line_embs`. Candidates: reuse of (r, J) after an accepted trial step in `lm`, a sparse normal-equation solve for systems above ~150 variables, caching the line embeddings per `x`.
- [ ] The cost of discovery on rigid figures (all flips return to the sampled chamber): an adaptive budget that stops after a figure's first stage-wise failures.
- [ ] Split a statement's clauses into independent groups (they share only earlier objects) and solve them as sub-stages, so a statement like 165_ costs the sum, not the product, of its parts. Needs sub-stage ids that map back to records (blame, minimal cores, `I340`).
- [ ] Order discovery misses a rare type behind a wall that 80 LM iterations of hinges do not cross (t02's `B < W < O < D` is found by random restarts on some seeds only): joint transpositions, path following in the hinge margin, or reusing the near-miss samples of failed runs.
- [ ] Real evaluator speed-up: candidates are a sparse normal-equation solve above ~150 variables, `_line_embs` per `x`, and fewer LM attempts per stage through better seeds.

## Next (v0.1.9)
- [ ] Importable global assertions (`E112` today), `use`-ing a forced global assertion as a rewrite rule for the proof engine, and a status ladder (conjecture with evidence → exact confirmation → proved) per assertion.
- [ ] Per-statement status inside one assertion is evaluated individually; an `assert ... : { a; b }` whose parts hold only jointly is reported as a whole only. Dedicated `unit`-level case tables.
- [ ] More certified summaries and automatic elimination of "definitional" hidden lines/circles (e.g. a line through two points, a circle about a centre through a point) without a registry.
- [ ] Path-following on the visible shape parameters (a tentative homotopy over the stated constant was dropped in v0.1.4).
- [ ] Audit of imported methods in the user's file (`--check-imports`), and per-method configuration types in the self-check.
- [ ] Cut stalled Levenberg-Marquardt iterations; target 100+ objects in a few seconds. *(v0.1.7: scalar rows vectorized above 12 rows, `_hinges` single allocation, divergence guard; v0.1.8: accepted-trial Jacobian reuse, about 2%.)*
- [ ] Further invariants beyond triple orientation (incidence of circles, order on circles); connectivity test by path tracking. *(v0.1.7: stage-wise flip discovery with the orientation signature.)*
- [ ] Explicit Gröbner / resultant check demo over $\mathbb Q$ for small systems, upgrading numerical fact and assertion evidence to certified results.

## v0.2: language, API, and QoL
- [ ] Variables and algebraic solving (find-the-length / find-the-angle): `var: x`, `dist(A,B) = x + 2`.
- [ ] If-then (`cond => cond`) as a *statement* and methods under `||`/`!` via explicit existential semantics. (`=>` already exists in v0.1.5 as the separator between the hypothesis block and the tested block of an `assert`; it is not a general operator.)
- [ ] Explicit non-degeneracy overrides (`allow coincide(A,B)`) for intentionally degenerate figures.
- [ ] Optional units `rad`, and directed angles as a library over undirected `angle`.
- [ ] Python-written modules (engine-linked), including fast built-ins for tangency / parallelism.
- [ ] Standard library growth: `parallel`, `bisector`, `tangent`, `circumcircle`, `foot`, `reflect`, `homothety`, then Elements Book I.3–I.10 on top of `elements.gmt` (each with its theorem as a `forced:` fact; doubles as a regression corpus).
- [ ] Bracket zip in `{}` (`point: {n,[k,l]} -> E; P`; see the TO-DO in `105_pmo27-1.gmt`).
- [ ] Concrete and comprehensive user's guide
- [ ] Shadow-free `-I` handling for hierarchical module names; `.gmt` extension check against other tools.
- [ ] Source-level formatter (`geomt fmt`) and editor syntax highlighting.

## v0.3: proving and deduction (`--prove`, `--deduce`)
- [x] Add realization-derived fact analysis with forced/partial classification for incidence, collinearity, betweenness, equal lengths, and equal angles.
- [ ] Forward-chaining deduction with named rules (angle chasing, Thales, power of a point, similar triangles); each derived fact stores its proof tree.
- [ ] Proof checker: statement + proof script → verified/failed step with reasons.
- [ ] Algebraic back-end (Gröbner/Wu) as fallback with certificate output.

## v0.4: interactive replica (`--render`)
- [ ] Export realizations to HTML/SVG; draggable free points re-solve the dependent objects live (reuse DOF information).
- [ ] Display hidden construction steps toggled by method.
- [ ] Alternate branches of `||` as selectable configurations.

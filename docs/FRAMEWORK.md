# GeoMT: Technical Framework  (v0.1.9 (2))

This file outlines GeoMT's routines at the technical level. It is not intended to be a user's guide for using the program. A more user-friendly documentation is planned on the roadmap.

## 1. Pipeline

```
 .gmt text ──lexer──▶ tokens ──parser──▶ AST ──elaborator──▶ IR ──realize──▶ verdict ──report──▶ text
                                          │  (imports, methods,   (objects +       (numeric engine)
                                          │   types, dimensions)   literals)
                                          └── diagnostics (shared by all stages)
```

| module | role |
|---|---|
| `errors.py` | `Span`, `Diagnostic`, `Diagnostics` (de-duplicating), `ParseError` |
| `lexer.py` | tokens; newline-significant outside `()`/`[]`; Unicode names |
| `ast.py` | syntax tree dataclasses (all carry spans) |
| `parser.py` | recursive descent, statement-level error recovery (reports *all* syntax errors) |
| `ir.py` | `Obj`, literals `LInc/LCenter/LEq/LLt` (+ internal `LCol/LPerp` from method summaries), `Clause`, `Record`, `Shadow`, pretty-printers |
| `elaborate.py` | name resolution, kind/dimension checking, DNF, broadcasting, method definition + expansion (with summaries), imports, assertions (`AssertionIR`) |
| `realize.py` | numeric realization engine: staged solving (statement by statement), analytic-Jacobian Levenberg-Marquardt, gauge/scale handling, certification, inequality hinges, genericity checks, DOF, distinct witnesses, free-object detection, method profile |
| `facts.py` | numerical relationship analysis over sampled witnesses; forced/partial fact classification (`sample_fact_sets` keeps the per-sample view) |
| `choices.py` | configuration-type analysis: order of forced-collinear points, case table of types × partial facts |
| `validate.py` | orchestration: branch enumeration, diagnostics from realization results, minimal conflicting statement sets (delta debugging) for E301/E302 |
| `summaries.py` | certified method summaries: registry keyed by the structural fingerprint of a method body, soundness argument |
| `certify.py` | numerical certification of a summary against its body (also `tools/certify_summaries.py`) |
| `assertions.py` | evaluation and resolution of assertions: truth of literals, existential witnesses, contexts, case tables |
| `methodcheck.py` | method self-check: each method defined in the file is realized on its own (E303/E304/I320, per-method profile) |
| `report.py` | terminal diagnostics + 8-section report file |
| `cli.py` | `geomt <input-file> [options]` |
| `stdlib/basic.gmt` | `perp`, `midpoint`, `between`, `beyond` |
| `stdlib/elements.gmt` | Euclid I.1 `equilateral`, I.2 `copy_segment` (imports `beyond` from `basic`) |

## 2. Language (as implemented)

### 2.1 Lexical
* `//` comments. Newlines end statements except inside `(...)`/`[...]`.
* The name of an object is any run of characters that are not whitespace and not in `(){}[],;:.=!&|<>+-*/^#"°`. So `A′`, `O₁`, `点`, `A'` are names. A run that is only ASCII digits (or `digits.digits`) is a number.
* Reserved words (not usable as names): `point(s) line(s) circle(s) method import assert dist angle`.
* Global names must not start with `_`. `_` alone is the **placeholder**; `_name` is a **scratch name** (method-local).

### 2.2 Grammar
```
program   := stmt*
stmt      := decl | methoddef | import | assertdef | cond
assertdef := 'assert' NAME ':' ['(' param (',' param)* ')'] block ['=>' block]     top level only
block     := '{' stmt* '}'                                                      (two blocks: hypotheses, then tested)
decl      := TYPE ':' item (',' item)*              TYPE ∈ point|line|circle (plural accepted)
item      := NAME                                   plain objects
           | cond '->' NAME (';' NAME)*             constrained; ';' shares the condition
stmt      := ... | tupledecl
tupledecl := '(' TYPE (',' TYPE)+ ')' ':' tcall (',' tcall)*     several objects declared by one call
tcall     := '.' NAME '(' args ')' '->' tuple (';' tuple)*       ';' = bracket broadcast over tuples
tuple     := '(' NAME (',' NAME)+ ')'
methoddef := 'method' NAME ':' '(' [param (',' param)*] ')' '->' outs NL* '{' stmt* '}'
outs      := param | '(' param (',' param)+ ')'                 the objects a call site constructs, in order
param     := TYPE '.' SCRATCHNAME
import    := 'import' ':' ( NAME | NAME '->' NAME | '(' NAME (',' NAME)* ')' '->' NAME ) (',' ...)*
cond      := or ;  or := and ('||' and)* ;  and := not ('&&' not)* ;  not := '!' not | atom
atom      := '{' NAME (',' NAME)* '}'               incidence of the placeholder with curves
           | num CMP num                            scalar relation, CMP ∈ = != < > <= >=
           | [NAME] '.' NAME '(' [arg (',' arg)*] ')'   method call (no NAME: receiver is `_`)
           | '(' NAME (',' NAME)+ ')' '.' NAME '(' [arg (',' arg)*] ')'   call with several receivers (outputs)
           | '(' cond ')'
arg       := NAME | '[' NAME (',' NAME)* ']'        bracket group: declarations only
num       := + - * / over  NUMBER ['°'] | dist(P,Q) | angle(P,V,Q) | '(' num ')' | '-' num
```
`{ }` has two roles, never ambiguous: inside a condition it is an incidence set; directly after a method header it opens the body.

### 2.3 Semantics
* GeoMT recognizes three primitive objects: points, lines, circles. Every object is distinct from every other unless the constraints force otherwise; forcing is reported as a degeneracy (`E302`). Hidden scratch objects of a method expansion are existential witnesses: they may coincide with visible objects (a method that draws line `AB` may redraw your `l`) but must differ from the other scratch objects of the same expansion.
* `L.points(P…)` (receiver line or circle; asserts incidence only, nothing implicit); `C.rad(O,A)` (center `O`, radius `OA`; order matters). `.points` on a point is rejected (degeneracy).
* Methods are dispatched on `(name, output kinds)`, so `.points` can serve lines and circles, and `m: (...) -> line` and `m: (...) -> (line, point)` are different methods. A method has *parameters* (inputs) and one or more *outputs* (the objects a call site constructs or attaches to). `point: .perp(l,m) -> A` and `A.perp(l,m)` are the same thing.
* `method M: (point._a, line._l) -> (circle._g, point._x)` is a *relation* among its parameters and outputs; the "outputs" are the slots a call site may construct. Call it with a tuple declaration `(circle, point): .M(A, l) -> (g, X)` (several tuples share the call with `;`, bracket groups broadcast as usual: `.M([A,B], l) -> (g, X); (h, Y)`), or attach it to existing objects `(g, X).M(A, l)`. The kinds, in order, must match the outputs (E108 otherwise); the receivers must be distinct (E126). A single-output method is the one-element case and keeps its sugar `X.m(...)`; calling a multi-output method with one receiver is E108 with a hint. Zero outputs are not allowed (a method with no output is a plain constraint pattern: write the constraints). A tuple declaration holds exactly one method call per item: further conditions on the new objects go in separate statements.
* Methods only in conjunctions. `||` and `!` are allowed over incidences and scalar relations. A method call under them is flagged as E120 (a method may create hidden objects and "no such construction" is not expressible).
* `point: {l} -> C; D` gives both `C` and `D` the condition; `point: {l} -> C, D` constrains only `C`. The declared name is visible only *after* its own condition; inside it, use `_`.
* In `line: .points([A,X],[B,Y]) -> l; m` each bracket is *one argument slot across the declared names* (a zip): `l = .points(A,B)`, `m = .points(X,Y)`. Plain arguments are broadcast to every name. Group length must equal the number of names (E113).
* `dist` → length, `angle` → angle (degrees at the surface, radians inside, range (0°,180°]). `+ - * /` follow dimension rules (length^a·angle^b); comparing mismatched dimensions is E115. A bare number adopts the other side's dimension (`angle(…) = 90` ≡ `= 90°`); coercion of a *non-zero* number to a length marks the figure as having an absolute scale (`dist(A,B) > 0` does not: zero carries no scale, v0.1.9 (2)).
* `=` and `!=` as before; `<`, `>`, `<=`, `>=` (v0.1.2) follow the same dimension rules (lengths with lengths, angles with angles, bare numbers adopt the other side's dimension). An inequality literal is stored as `LLt(a, b, strict)`: `>`/`>=` swap the sides and a negation folds into the operator (`!(a < b)` is `b <= a`), so inequalities are always positive literals and are enforced while solving. A strict inequality that the rest of the construction squeezes into an equality is E302; contradictory inequalities are E301.
* Disjunction is expanded to DNF (cap 64 alternatives per condition, 32 realized branches per program). `!`/`!=` on equalities and incidences are genericity assertions: not enforced during solving, checked afterwards; if forced to fail → E302.
* GeoMT lines are undirected and there are no rays, so "produced beyond B" is an order statement and must be written as inequalities on distances. `basic.gmt` provides `.between(a,c) -> b` (b strictly inside segment ac) and `.beyond(a,b) -> c` (c on line ab past b, Euclid's postulate 2). A construction that leaves such a choice open has several configuration types (see section 3.2).
* A scratch declaration that carries a condition (`point: {_l} -> _a`, `circle: .rad(_a,_b) -> _f`) is part of the construction and is never reported, whether or not it is referenced again. Only plain scratch declarations (`point: _a`) that are never referenced are flagged. A parameter that is never referenced is W202.
* A method sees the globals and methods that existed at its definition (lexical snapshots `snapshot`, `mtable`). Scratch names are required for everything the method declares. Method bodies are checked at definition time by a dry-run expansion with placeholder objects (same code path as real expansion). A method that fails its check is poisoned: calls to it are silently skipped, so one bad definition does not cascade.
* Modules (`name.gmt`, searched in: importing file's dir, `-I` dirs, `$GEOMT_PATH`, stdlib) may contain only method definitions and imports (E112). `import: M` imports all methods; `import: (a,b) -> M` / `a -> M` imports selected names (all overloads) plus, privately, their dependency closure. Dependencies are listed in the report and as info `I301`.

### 2.5 Assertions (v0.1.5)
An assertion adds nothing to the figure (objects, clauses and DOF of the file are unchanged). Instead, its statements are tested against realizations.

```
assert LocalAssertion:                    // about the configuration of this file
  {
    ...                                   // may name the file's objects
  }

assert GlobalAssertion: (point._a, point._b, circle._h)    // a theorem / lemma over its parameters
  {
    ...                                   // may name only the parameters and its own scratch names
  }

assert WithHypotheses: (...)             // optional hypothesis block, imposed first
  { H1; H2 } =>
  { C1; C2 }
```
* **Local** assertions are about the configuration of the whole file (statement order does not matter). **Global** assertions take parameters with the syntax and kinds of method parameters (scratch names, `E131` otherwise); their context is generic objects of those kinds, realized with the hypotheses imposed. A global assertion cannot mention file objects (`E101`, with a note).
* The statements are ordinary conjunctions (`=`, `!=`, `<`, `!`, `||`, `{..}`, method calls to *state* configurations in hypotheses). Scratch names (`_P`) declared in the tested block are existential witnesses ("there is a point `_P` such that ..."); scratch objects of one assertion are pairwise distinct, as for a method. Hypothesis blocks are elaborated like file statements (methods allowed, summaries used) and may declare scratch names visible to the tested block.
* Builtin methods in a tested statement (`l.points(C)`, `c.rad(O,A)`) are predicates, not constructions, so `!l.points(C)` and `l.points(C) || ...` are legal there (in a declaration they stay constructions).
* Resolution per assertion: *forced* (true in every sampled realization of its context), *partial* (true in some, false in others: it holds in some configuration types or for some values of the free parameters), *false* (false in all: refuted, with a counterexample), *undetermined* (no usable realization: vacuous hypotheses, undefined everywhere, time limit). Diagnostics: `I401` forced, `W401` partial, `E401` false, `W402` undetermined. A false assertion makes the verdict INVALID.

## 3. Realization engine (how "holds generally" is decided)
### 3.1 Solving
The DSL has no coordinates, but the *checker* needs a witness. Each object gets parameters: point $(x,y)$; line $(\theta,d)$ with $x \cos\theta+y \sin\theta=d$; circle $(cx,cy,s)$ with $r=e^s$ (clamped: a runaway Levenberg-Marquardt step is rejected, never fatal). Each positive literal becomes residual equations (incidence, center, scalar equation; angle equalities use cosines). Inequalities become hinges. Jacobians are analytic (forward-mode derivatives of the scalar expressions; vectorized NumPy blocks for incidences, centers, distances and radii).

The program is realized statement by statement. A pool (up to 12) of realizations of the first $K$ statements is extended to $k+1$ by solving the new objects first, then everything; if no member can be extended a global multi-start over the stage is the fallback. Hard problems become chains of small ones, and the first stage that cannot be extended names the statement to blame.

A *zero* constant is not an absolute length (`dist(P,Q) > 0`, `>= 0`: since v0.1.9 (2) `coerce` leaves the figure scale-free; a figure that was made absolute by such a statement lost its scale pin and could slide into the collapse of everything to a point, which satisfies every equation: Problem 10, `188_`). The similarity group is pinned by whatever visible objects exist (first point at the origin, second on the x-axis; for circle-/line-only figures the analogous pins). When every absolute statement is an equation whose sides are homogeneous of degree one (`dist(A,X) = 14`, `dist(X,Q) = 6`, `AB + CD = 9`, ...), the first one that is a plain length is taken out of the system and every other one becomes the ratio $f_j = (c_j/c_1) f_1$; the search runs with the ordinary scale pin, where relative statements are solved reliably, and each realization is rescaled *exactly* by `c_1 / f_1` at the end (all the other equations are homogeneous, so they keep holding; the samples are in the stated unit). This is sound for *ok* and *inconsistent* verdicts; a *degenerate* verdict is re-examined with the unit kept, because the ratio problem also has the all-points-collapsed solution that the stated lengths forbid (`dist(A,B)=3`, `dist(A,B)=4` is E301, not E302). Figures with absolute inequalities, negated or non-homogeneous absolute literals keep the earlier route: the scale pin is dropped and the figure is *nondimensionalized* (lengths measured in a unit derived from the stated constants, tracked by dimension exponent) with an exact similarity pre-scale once the first absolute statement is reached (`_prescale`), and a normalized extent before it (`_normalize`), so a right triangle with legs `1e-6` or `1e6` behaves like one with legs `1`. Reflection in the x-axis is not pinned and is quotiented out when comparing samples.

Per stage, restarts rotate through margin tiers `0.05, 0.05, 0.01, 0.002, 0 (scale-pinned), 0`: the margin is both the repulsion between must-differ objects and the safety margin of every inequality, so samples do not pile up on `a = b` boundaries. The margin-free tiers are a fallback used only while no sample with margin exists, but they still keep the scratch objects of one method expansion apart; every sample is finally polished with margin 0, so only a *forced* equality ends on a boundary. A rigid figure that keeps rediscovering itself stops after 8 repeats.

A tiny residual is not evidence near singular points (tangent circles, nearly collinear points): the equations can hold to 1e-14 at configurations 1e-6 away from any exact solution. A candidate is accepted only if its minimum-norm Newton correction is $\le 10^{-9} \cdot \text{scale}$; otherwise it is polished with Gauss-Newton, which converges (linearly) onto the true, usually degenerate, solution it was shadowing, where it is then reported.

Coincidences that make the model meaningless (an angle with a coinciding vertex or end, where "coinciding" for an angle's vertex/end pair means closer than 1e-5 of the figure, ten times looser than for other pairs. Only coincidences of visible objects (or of visible with hidden), violated `!`-literals and strict inequalities squeezed to equality are forced degeneracies.

Outcome per branch:
* equations satisfied and no degeneracy in ≥1 attempt → **consistent**; DOF = dimension of the solution set projected to visible objects, modulo similarity (inequalities do not reduce it);
* equations satisfied only with coinciding objects, violated `!`-literals, or strict inequalities forced to equality → **E302 forced degeneracy**;
* never satisfied → **E301 inconsistent** with the most violated constraints and their source lines;
* `--time-limit` exceeded → **E305 undecided**.

For E301/E302 the failing statement is reported together with a *minimal conflicting core*: the earlier statements that cannot hold together with it, shrunk by delta debugging (at most 36 feasibility checks / 20 s; if the budget runs out the list is marked "a subset of"). Statements not needed for the conflict are counted but not listed.

An object is *free* when freezing every other object still leaves it a continuous freedom (rank-deficient Jacobian block): a point sliding on a line, an arbitrary witness. Free hidden objects carry no information (their position is an arbitrary choice) and are ignored by the order analysis.

**Search details added in v0.1.4.**
* A new point on two placed curves starts at one of their intersections; a new line through placed points starts through two of them; a new circle starts at its stated centre through a stated point (or the circumcircle of three); a point with a stated distance to a placed point (`dist(_a, _) = dist(_a, _b)`) starts on that circle.  Seeds are nudged slightly off their curves (they would otherwise sit on kinks of `|t - a| = |t - b|`), a quarter of the placements stay uniformly random, and a point on a *single* curve is left to the random placement (starting exactly on a line makes distance ratios like `AM = 10^6 BM` crawl into the kink).
* A lineage that merely rediscovers its own child stops after two duplicates (the old counter let one rigid lineage exhaust the stage's budget and shrink the pool 12 -> 2); the stretched last-resort members are deduplicated too; intermediate stages keep one realization per declared figure (scratch witnesses that differ only in an arbitrary point do not crowd out different figures); valid but *stretched* realizations (an object more than 150x the closest pair away) are a last resort; a stage that places nothing (a pure equation or inequality) tries the members closest to satisfying it first and perturbs the member itself on retries.
* The final margin-0 polish still keeps one method's scratch objects apart (`HIDDEN_GAP`), and a candidate that stalls at 1e-6..1e-3 (Levenberg-Marquardt crawls towards a nearly singular root) is finished by Gauss-Newton when that does not violate an inequality.

### 3.2 Configuration types (`choices.py`)
Several discrete configurations can satisfy the same constraints without any continuous deformation connecting them: the second intersection of a circle with a line, "which side" an extension point falls on, ... Euclid's I.2 is the textbook case. The invariant used to separate them is the order of points along a line they are forced onto: points that must differ cannot pass through each other, so within one connected family that order never changes. Over the sampled configurations GeoMT
1. finds every maximal set of points collinear in *all* samples (visible points and hidden determined points);
2. records their order per sample (3-point sets: which point is in the middle);
3. groups samples into types (distinct combinations of the varying orders) and tabulates every *partial* exact fact (see `facts.py`) against the types. A fact that is all-or-nothing on every type is type-determined: it holds exactly in the listed cases.

Since v0.1.9 the same is done for circles: points forced onto a common circle (a set of at least 4 in all samples; fewer have no cyclic order to speak of) have a cyclic order, up to rotation and reflection, that no continuous deformation changes (also through the limit where the circle becomes a line). `choices.find_cycles` is the counterpart of `find_lines`; the case table has one column per line or circle (`L1 = order along {X, Y, P}`, `L4 = cyclic order around {A1, X, Y, A, B}`). Four free points on a circle: 3 types (`167_`), with the inscribed-angle facts type-determined.

Reported in section 7 of the report (order of forced-collinear lines, case table) and as info `I310` on the console, but only when some exact fact holds in some types and not in others, since that is the symptom that matters. Since v0.1.8 the partial facts of one equivalence class are one column of the table (`F1 = angle(A,B,C) = angle(D,E,F) = angle(G,H,I)`, see 3.7); `choices.find_lines` is the shared first half (lines and their orders), also used by order discovery (3.2d).

### 3.2a Discovery of rare configuration types (`discover.py`, v0.1.7)
Random restarts sample the common configurations. A rare one (the quadrilateral that is not convex) may never be drawn, and an assertion that holds only in the common chamber then looks forced. Discovery looks for neighbouring chambers on purpose.
* The orientation (sign of the cross product, 0 when nearly collinear) of every triple of visible points, taken up to the global mirror. Different signatures cannot be deformed into each other without a triple becoming collinear.
* For each stage that places visible points, a point born there is reflected in the line through two earlier points (80%) or through an earlier point (20%) in a member of that stage's pool, and the stage is re-solved. Flipping the finished figure does not work, as everything built on the point is stale and the solver falls back into the old chamber. A flipped realization in a signature the stage had not shown is a *lineage*; all lineages are carried through the later stages together by `_stage_solve`, so the cost is one extra narrow pass. Final realizations in signatures the random search had not reached are appended to the samples.
* Every kept realization is a genuine, verified solution of the full system: discovery can only *add* evidence and counterexamples. It cannot prove that no further chamber exists. Budget: half of the main search's attempts; `--no-discovery` switches it off; internal solves (method self-check, summary certification) never use it. The report/branch result carries `disc_tries` and `discovered`.

### 3.2b Solver robustness at equation-only stages (v0.1.7)
A stage that places nothing (`angle(C,A,D) = angle(C,B,X)`) moves existing objects onto a new equation, and a plain Levenberg-Marquardt run often follows a valley to a root at infinity (coordinates grow, an angle tends to 180 degrees). GeoMT has four measures:

1. `lm(..., blow=BLOW x extent)` aborts a run whose coordinates explode;
2. `_follow`: continuation in the right-hand sides, new equations = (1 - t) r0 for t = 0..1 with an adaptive step, warm-started, used as the second deterministic attempt (it stays in the configuration it started from and fails fast when the path leaves);
3. `_regrow`: survivors are perturbed (jitter 0.05-0.8) and re-solved until the pool is full again (also when degenerate candidates were met on the way: they matter only when nothing valid is found, and a pool that stays at 1 makes every later stage descend from one ancestor, whose arbitrary choices -- the side of B on which a free point lands on a tangent -- may be the wrong ones);
4. `solve_branch` repeats the whole search (up to `RESTARTS` = 2 times, other random placements) when a stage failed with a near-miss (best residual 1e-9..1e-3) and the multiple-root probe found nothing; a genuine inconsistency has a large best residual and is not repeated.

### 3.2c Scalar rows, batched (`_Prog`, v0.1.7)
Equations/inequalities that are not simple point-line-circle incidences or distance/radius sides (angle equalities, products, ratios) are `System.sc` / `slow_ineq` rows. From `PROG_MIN` = 12 rows their expression trees are merged into one DAG (sub-expressions evaluated once), leaves are evaluated in numpy batches by kind and operators level by level with dense gradient rows, using the derivative rules of `_evg`/`_cos_g` (which remain the reference). Below 12 rows the scalar loop is faster (numpy overhead: measured 4x slower at 1-2 rows) and is kept. `_hinges` fills one preallocated Jacobian.

### 3.2d Order discovery (`discover.OrderDiscovery`, v0.1.8)
The flip moves of 3.2a reach what a *born point* can swap into. Some types are walls in the space of a free *shape parameter* instead: in the orthocenter figure the triangle is acute or obtuse at A, B or C (4 types), and no reflection of a point turns one into another (v0.1.7 reported 3 types on 6 of 8 seeds). What separates the types is known, though: the order of the points forced onto a line. So, after the lift, for every line L (varying ones first) and every order one adjacent transposition away from a known sample's order, the construction is solved with order hinges (`|ab| < |ac|`, `|bc| < |ac|` for each consecutive triple, as margin-`ORD_MU` hinge rows) from that sample, polished without them, and kept only if it is an exact, verified realization whose order signature no sample had. The other lines are deliberately left free (an obtuse vertex changes several lines at once; pinning them makes that type unreachable). Starts are taken round-robin over the known types (a target is usually reachable from one neighbour only), at most `ORD_RUNS` = 40 LM runs (fewer on big systems), and the search stops after `ORD_STALL` = 20 runs without a find. A failed run says nothing: types are not excluded by it. Seed independence is now tested on the orthocenter (4 types on every seed) and on `123_`; on the radical-axis figure the count rose from 6 to the full 9 (P inside both circles, or outside with 2 x 2 x 2 further orders). Cost on the stress tier: about 9% (the 20-run stall limit on figures with nothing to find). `--no-discovery` switches it off with the flips. Known miss: a rare type behind a wall the hinges cannot cross within 80 LM iterations (t02's `B < W < O < D` order is found by random restarts on some seeds only).

### 3.2e Cyclic order (`choices.find_cycles`, v0.1.9)
Sets of at least 4 points that lie on one circle in every sample are found by taking, for every triple of points (numpy, blocks of `CYC_CHUNK` = 4000 triples), the circle through it and collecting the points on it (`1e-6` of the figure) in the first sample; only triples that collected a fourth point are evaluated in the next sample, and so on. Maximal sets are kept (`_concyclic_sets`; skipped above `MAX_CYCLE_POINTS` = 100 visible points). The cyclic order of a sample (`_cyc_order`) is read from the angles around the circle through the farthest pair and the point farthest from their line, canonicalised up to rotation and reflection; two points closer than 1e-7 of the figure on the circle make the order undefined. A hidden point that cannot be separated from another point of the set is dropped (`_prune_hidden_cyclic`, strict, as the cyclic order has no pairwise swap). The extra invariant makes more facts type-determined (radical axis 9 → 21 types over 22 samples). `OrderDiscovery` (3.2d) aims at line orders only: the cyclic orders a figure shows are those the random search and the flips reach (roadmap).

### 3.2f Path tracking (`paths.py`, `--paths`, v0.1.9)
The invariants say when two realizations *cannot* be connected; the tracker looks for a connection. From realization `xa` it follows the solution manifold {F(x) = 0} to `xb`: predictor = steepest descent of the distance between the visible points, projected on the null space of the Jacobian; corrector = minimum-norm Gauss-Newton; step halves when the corrector fails, the distance does not decrease, or the closest pair of objects that must differ (points, circles by centre and log radius, lines by embedding) would come closer than half its previous distance. The test runs over the whole step (`_gap(x0, x1)` is the closest approach along the segment in the space of the difference vectors), so a step cannot jump over a coincidence. Outcomes: `connected` (the target reached: a numerical certificate that both are in one family), `blocked` (two objects within `WALL` = 2e-4 of the figure's size: the *wall* is named; evidence about this path only), `stuck` (no descent left, or the step budget). `connect` also tries the mirror image of the target; `analyze_paths` tracks every sample of a type from its three nearest joined ones and, between types, the first samples of each pair (budget 60 tracks). The tracker is greedy: a start whose shortest way to the target runs through another point is blocked although a longer way exists (four free points on a circle with 12 attempts: one sample of type 3 stays unjoined). It is used as an oracle in the tests: it must never connect two samples of different types. If it ever does, either an invariant is wrong or the wall test missed a coincidence; both happened once during development.

### 3.2g Genericity of the samples and independent parts (`generic.py`, `_repair_parts`, v0.1.9 (1))
* The samples are meant to be generic members of their types: a claim true in all of them is a consequence, a claim true in some depends on parameters or the type. The solver also produces members on measure-zero sub-loci (an isosceles triangle among the samples of a free one). `genericize` finds them by the *vanishing test*: facts that hold in a sample to 1e-5 (`DETECT` = 100 x the fact tolerance) and disappear under a deformation of `EPS_BIG` / `EPS_SMALL` of the figure along the tangent space of the final system (`paths._project`, `paths._correct`; two random directions per size, union; the facts must vanish at both sizes so a nearby wall does not count). A special sample is replaced by a deformation of 2-10% of the figure that passes the tracker's own safety checks (`_verify`, `_stretched`, gap not below half, triple orientations kept) and breaks the vanishing facts by 1e-4; if none passes, it is dropped while at least two others remain. A private random stream is used, so a figure without special samples is bit-identical to before. Skipped above 26 points (`MAX_POINTS`).
* The vanishing test has a false-positive rate that grows with the figure: a relaxed tolerance `k` x `ANGLE_EPS` admits about `C(m,2) * 2k * ANGLE_EPS / pi` accidental equal-angle pairs (m = n^3/2 angles of n points), each of which vanishes under any deformation. At 20 points and `DETECT` = 100 that is about 22 per sample (measured), so almost every sample looked special and the ones without a generic neighbour were dropped (Problem 10: 8 of 10, a whole configuration type). Since v0.1.9 (2) the multiplier is `_detect_scale(n)`: `DETECT` while at most `MAX_ACCIDENTAL` = 0.5 accidents are expected (up to about 10 points), lowered to the fact tolerance itself at 20 points; and at most half of the pool (never below two samples) is dropped, the most special first; the rest is *kept* and said so in the `genericity:` line.
* `_try` keeps the joint solve of a statement's new objects and, only if it fails, calls `_repair_parts`: `_parts` groups the new columns of the Jacobian that share no row (an object's columns stay together), and each part that did not close is re-seeded alone (`REPAIR_TRIES` starts, LM over its columns). The final polish is joint again. Nothing about stages, records or blame changes.

### 3.7 Implied statements and chained equalities (v0.1.8)
* Before statement k is imposed, `realize._implied` evaluates its equations on every member of the pool (the realizations of statements 0..k-1): if all residuals are below `IMPLIED_TOL` = 1e-8, the statement constrains nothing and is reported as info ("`dist(A,P) = 35` is implied by the statements above it"), with a note that a *numerical* constraint such as an absolute length is then not a free premise. It is what an assertion tests, run automatically; it ships with the same evidence caveat. Rules: only equalities (a sample that happens to satisfy `angle(A,B,C) < 90` is no evidence); only literals whose objects are all born before the statement (a statement that declares its own object cannot be implied by earlier ones); the literals of one summarized method call are judged together; absolute lengths are tested in the engine's scale-free form (the first plain length, which only fixes the unit, is never reported); a statement is reported only if it is implied in *every* realizable branch. The statement is still imposed (harmless), and the report marks it in section 6 (`[implied by the statements above]`).
* Every IR literal carries `span`, the extent of the atom it was lowered from (`Rel.extent`: lhs through rhs; `Call.extent`: receiver through the closing parenthesis; `Inc.extent`: the whole `{...}`), and, inside a method body, the span in the method's file. E301 now points its caret at the most violated sub-expression *of the failing statement* when it has one, and every line of the "most violated" list ends with `<- file:line:col: \`text\``. Positions (`span`, `extent`) are excluded from the structural fingerprint that binds summaries to methods (`summaries._canon`); a test guards this because including them silently switches summaries off.
* `facts.merge_facts` joins facts that say one thing about one equivalence class: `dist(A,B) = dist(C,D)`, `dist(C,D) = dist(E,F)` become `dist(A,B) = dist(C,D) = dist(E,F)`; the triples of one line become `A, B, C, D are collinear`; points on one curve `A, B lie on circle w`. Facts are merged only when they have the same *token* (classification, and for partial facts the exact set of realizations that support them), so the chain is sound for equality is transitive. The raw pairwise facts (`BranchResult.facts`, `Choices.explained`) are unchanged for tools and tests; the report shows `fact_lines` and `Choices.merged` (measured, seed 0: Euler line 263 facts as 78 statements and a case table of 20 columns instead of 88; radical axis 317 as 230 and 184 columns instead of 251: chaining only helps where equalities form classes).
* `lm` evaluates the Jacobian together with the first trial step (98% of the steps are accepted at the first trial), so the next iteration does not evaluate the same point again. Results are bitwise identical (residuals of the value-only and Jacobian paths are bit-equal; checked on 866 evaluations and on both corpus tiers by `corpus_snapshot --diff`); measured gain is small, about 2% (value-only evaluations were never the cost: see the roadmap).

### 3.2h Declared facts are closed before they are subtracted (`facts._declared_closure`, v0.1.9 (2))
* The facts of the report are the *non-declared* consequences. "Declared" is now the closure of the declared literals under the obvious consequences, not only the literals: equalities are transitive (a union-find over distances, angles, radii and constants: `AB = CD`, `CD = EF` declare `AB = EF`; `AB = 3`, `CD = 3` declare `AB = CD`; a constant joins quantities of one kind only), and a circle with a declared centre `O` gives `radius = dist(O,P)` for each declared point `P` on it. So `.rad(O,A)` (`center = O`, `radius = dist(A,O)`) declares `A` on the circle, and the points of one circle with a declared centre are equidistant from it. What remains is a theorem (`.rad(O,A) && .points(B)`: the base angles `OAB = OBA`). The closure is only about what the statements *say*; a consequence that needs a computation (a perpendicular bisector, a midpoint's definition through a method that is not summarized) is still a fact.

### 3.3 Soundness
It is important to note that all of this is numerical, for now at least. "VALID" here really means a generic realization exists (strong evidence the construction is sound); E301 is strong evidence of inconsistency, but it is nonetheless not a proof. Types and partial facts reflect the *sampled* configurations, so a rare type can be missed, and `--samples` / `--attempts` trade time for coverage. Exact/symbolic confirmation is on the roadmap.

### 3.4 Method self-check (`methodcheck.py`)
Every method defined in the checked file (modules such as `stdlib/basic.gmt` can be checked by running `geomt` on them) is expanded once with its parameters and outputs as ordinary visible objects and realized with the same staged engine, so each body statement is a stage. Reported per method (section 4 of the report):

* `E303` the body can never be satisfied (with the minimal conflicting statements); `E304` it is satisfiable only if objects coincide, e.g. forces an output onto an argument (every call would be E302); `W303` undecided (time limit);
* the "profile", from the tangent space of the solution set at a generic realization: how many independent conditions the body puts on its own arguments and which parameters they involve (info `I320`; e.g. `perp` requires its two lines to be perpendicular), and how many degrees of freedom the outputs keep once the arguments are fixed (`0`: fully determined, as for `midpoint`; `1`: the caller still chooses, as for `between`).

A method with `E303`/`E304` makes the program invalid and call-site realization is skipped.

### 3.5 Eliminating method witnesses: certified summaries (`summaries.py`, v0.1.5)
A method body is an *existential statement*: "there are scratch objects S with body(P, O, S)". The engine used to search for S together with everything else (a `perp` call alone carries five scratch objects, twelve variables). For a short registry of leaf methods the projection of the body onto its own (parameters, outputs) is known exactly and is a handful of ordinary constraints; the call then contributes *those* and no hidden objects:

| method | summary |
|---|---|
| `perp(l,m) -> a` | `a` on `l`, `a` on `m`, `l` ⟂ `m` (new literal `LPerp`: cos(θl−θm) = 0) |
| `midpoint(a,b) -> m` | `a, b, m` collinear (`LCol`) and `|am| = |bm|` |
| `between(a,c) -> b` / `beyond(a,b) -> c` | collinear and `|ab| < |ac|`, `|bc| < |ac|` |

* The fingerprint is a hash of the alpha-normalised body (signature kinds, scratch names renamed canonically, spans ignored); bodies mentioning a global or calling another user method are never bound. A copy of the stdlib body under another name is recognised; an edited body is not.
* Soundness argument per entry (the `proof` field) and numerical certification (`certify.py`): every realization of the full body satisfies the summary (random sample, 1e-9), both have the same number of degrees of freedom, and random solutions of the summary alone *lift* back to full realizations. `tools/certify_summaries.py` and the test-suite run it and also check that every fingerprint still matches a stdlib body (drift test).
* The full expansion is kept as a `Shadow`. After the reduced figure is solved, every realization is *lifted* (`realize._lift_pool`: one small witness search per call, from construction-aware starts) and the complete system is verified; the report's DOF, facts and configuration types are computed on the full figure. If no sample lifts, the whole validation is repeated without summaries (`I330`). `--no-summaries` restores v0.1.4 behaviour (the corpus is run both ways and must agree: `tools/run_corpus.py --compare-summaries`).
* Four methods; hidden lines/circles of other methods (and of user methods) are still searched; the registry is part of the engine (a user-level `summary:` declaration is on the roadmap).

### 3.6 Assertion evaluation (`assertions.py`, v0.1.5)
1. A local assertion without hypotheses is evaluated on the samples of the file's own realization (`BranchResult.samples`, per branch of `||`). With hypotheses the figure is realized again with them imposed (a pseudo-program: file objects + hypothesis sink); a global assertion realizes its parameters plus the hypotheses alone. Hypotheses that cannot be realized make the assertion *vacuous* (undetermined, never forced).
2. Truth of a literal (three-valued) at a sample, in the nondimensionalised unit of the assertion's own constants: equalities with relative tolerance 1e-7, strict inequalities with margin, `!` as negation, an angle at coinciding points is undefined.
3. A clause that mentions scratch objects of the assertion is solved existentially: the witnesses are the unknowns of a small Levenberg-Marquardt problem with the sample's objects fixed (the same machinery that lifts eliminated method witnesses), up to 14 construction-aware starts, every alternative of `||` (cap 24); the candidate must satisfy *all* literals (inequalities, negations) and keep the witnesses pairwise apart.
4. Resolution over all samples and contexts as in 2.5; per statement the counts true/false/undefined are kept (a statement is evaluated together with the declarations it needs). For *partial* results the case table of the context's configuration types (`choices.Choices.groups`) is extended by an *assertion* column, and when a single order condition (or a conjunction of two) selects exactly the samples where it holds/fails the report says "holds/fails exactly when ...".
5. Sample counts matter: a rigid context has one sample (modulo similarity), a figure with free parameters up to `--samples` (12).

The multiple-root probe (3.1): when a stage fails but its best attempt is almost a solution (residual between 1e-9 and 1e-3, no degeneracy found), `_multiroot_probe` runs 600 minimum-norm Gauss-Newton steps without repulsion; a convergent run to an exact solution with coinciding objects, a violated `!`, or an equality-squeezed strict inequality turns the verdict into E302.

## 4. Diagnostics
| code | meaning | code | meaning |
|---|---|---|---|
| E002/E003 | syntax / misplaced statement | E114 | unknown function |
| E101 | undefined name | E115 | dimension mismatch |
| E102 | redeclaration (overwritten object) | E116 | division by zero |
| E104 | reserved/invalid name | E117 | degenerate angle |
| E105 | `_` or `{}` outside a declaration | E120 | method under `||`/`!` |
| E106 | `_name` outside a method | E121 | too many DNF alternatives |
| E107 | non-scratch name inside a method | E122 | arity |
| E108 | no such method for these receiver kinds (hint for multi-output methods) | E123 | `.rad` with identical points |
| E109 | kind mismatch | E124/E125 | missing method / module |
| E110 | method redefinition / import clash | E111/E112 | cyclic import / module declares objects |
| E113 | bracket group arity | E126 | duplicate receivers in a tuple call |
| E301 | no realization (inconsistent) | E305 | undecided at the time limit |
| E303 | method body can never be satisfied | E304 | method body forces a degeneracy |
| W303 | method check undecided | I320 | method constrains its own arguments |
| E302 | forced degeneracy (incl. strict inequality forced to equality) | W201/W202 | plain unused scratch object / unused parameter |
| W203–W206 | constant relation, `dist(A,A)`, empty/duplicate `.points` | W304 | branches truncated |
| I301 | import pulls dependencies | I302 | realization skipped |
| E130 | duplicate assertion name | E131 | assertion parameter is not a scratch name |
| E401 | assertion is false (refuted) | I401 | assertion is forced |
| W401 | assertion is partial | W402 | assertion undetermined (vacuous, undefined, time limit) |
| I330 | run repeated without method summaries (a lift failed) | W403 | scratch point of a method coincides with a declared point in some samples |
| I310 | configuration types: a relation holds only in some | I340 | statement implied by the statements above it |

Exit codes: `0` valid, `1` invalid, `2` usage/IO error.

## 5. Report (`<input>.report.txt`)
1 Summary (with assertion counts) · 2 Diagnostics · 3 Imports (with dependencies) · 4 Method definitions (with the self-check result and profile) · 5 Objects (incl. hidden) · 6 Relations (each source line → lowered literals, hidden objects created; implied statements marked) · 7 Realization (per branch: status, DOF, observed consequences with equalities chained, order of forced-collinear points, and, when the construction has several configuration types, the case table) · 8 Assertions (status, evidence counts, per-statement counts, case table, counterexample; only when the file has assertions).

## 6. Extension points
* New primitives: add a literal in `ir.py`, a residual in `realize._res`/`_item`, a built-in entry in `elaborate.BUILTIN` + `builtin()`.
* New modes (`--prove`, `--deduce`, `--render`) consume `Program` (objects, clauses, records) and `BranchResult` (distinct visible numeric witnesses are available from `solve_branch`; realization-derived facts are structured in `fact_results`).
* New analyses over samples: `BranchResult.samples` (distinct complete configurations, hidden objects included, up to reflection) and `BranchResult.free_ids` are the inputs; `choices.analyze_choices` is the model.
* Python modules: the loader (`load_module`) is the single place to add `.py` modules exposing `methods`.

## 7. Known limitations (v0.1.4)
Numeric (not exact) verdicts; figures with long construction chains followed by a *value* statement (an absolute length or ratio that must move a shape parameter a long way) are found reliably but slowly and the search budget is shared between the methods' scratch witnesses, which carry no information of their own (eliminating them is on the roadmap); a forced degeneracy that is approached only asymptotically (a multiple root, e.g. `054_parallel_lines_meet` in the corpus) may be reported as E301 instead of E302 depending on the seed (both reject the program); scalar relations other than distance/radius equalities still use the slower per-row derivative path; no variables/if-then; tangency/parallel/perpendicular not primitive (user-defined); disjunction capped at 32 realized branches; configuration types are found by sampling (a rare type can be missed) and distinguished only by the order of points on forced lines; every relation is a *constraint*, there is no way yet to state a *claim* to be tested against the construction (the workaround is to omit it and read the forced facts); the method self-check realizes generic arguments only, so it does not know for which arguments a method with preconditions is meant to be called (it reports the preconditions instead); only methods defined in the checked file are self-checked.

## 8. Corpora
`tests/corpus/` has two tiers (see `tests/corpus/README.md`): `regression/` (deliberately simple configurations, one feature each: feature tests and regression detection; assertions included) and `stress/` (complex contrived configurations: Olympiad-style configurations, nine-point circle, Simson, Pappus, Desargues, Euler line; run only after the regression tier passes). Each program starts with `// expect: VALID | E301 | E302|E301 ...` and optionally `// assert: Name=forced, Other=partial`. `python tools/run_corpus.py [--tier regression|stress|all] [--seeds 0 1 2] [--compare-summaries]`; `all` skips stress if regression failed. `pytest` runs the fast regression programs; `GEOMT_FULL_CORPUS=1` adds the slow ones and the stress tier.

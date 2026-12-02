# GeoMT

**Geometry-based Multi-purpose Tool**: a small language and command-line tool for *synthetic* planar Euclidean geometry. You describe a construction in terms of points, lines and circles, and GeoMT checks that the figure can exist, finds out what else it forces, and tests claims about it.

> **Status: alpha (v0.1.8).** The language is still moving, and the documentation of the DSL and CLI is deliberately sparse until v0.2. GeoMT's verdicts are **numerical evidence, not proofs** (see [Soundness](#soundness-what-valid-means)).

```
// examples/04_user_method.gmt (shortened)
import: perp -> basic

method parallel: (point._p, line._l) -> line._m
  {
    line: _k
    point: .perp(_l, _k) -> _f
    _k.points(_p)
    _p.perp(_k, _m)
  }

point: P
line: l
line: .parallel(P, l) -> m
point: {l, m} -> X          // two parallel lines have no common point
```
```
$ geomt examples/04_user_method.gmt
error[E302]: the constraints force a degeneracy: lines l and m coincide
  --> 04_user_method.gmt:18:1
   18 | point: {l, m} -> X
      | ^^^^^
      = note: cannot hold together with these earlier statements:
      = note:   line 14: `line: .parallel(P, l) -> m`
      = note: every non-degenerate attempt failed; objects are assumed distinct unless the construction forces otherwise

04_user_method.gmt: INVALID
```

## Why GeoMT

Olympiad-style figures are easy to write down and easy to get subtly wrong. GeoMT is built to find these before a proof or an illustration is made.

* The language has no coordinates, vectors or rays. Objects are points, lines and circles; scalars appear only through `dist(P,Q)` and `angle(P,V,Q)`.
* Perpendicularity, midpoints, parallels, tangency, ... are not built in. They are *methods* written in the language itself (a small standard library is included), so the definition of "perpendicular" is always visible and checkable.
* Every object is distinct from every other unless the construction *forces* a coincidence, and a forced coincidence is reported (`E302`), not silently accepted.
* Every run writes a readable report (diagnostics, objects, relations, observed
  consequences, configuration types, assertions) and says plainly when something is only evidence.

## Install

GeoMT needs Python 3.9 or newer and NumPy. It is not on PyPI yet; install from a clone:

```bash
gh repo clone peaR-red/geomt
cd geomt
pip install -e .
geomt --version
```

## Use

```bash
geomt examples/01_midpoint.gmt          # validate; prints the verdict, writes examples/01_midpoint.gmt.report.txt
geomt prog.gmt -o report.txt --seed 3   # choose the report path and the random seed
geomt prog.gmt --no-report -q           # verdict and errors only
geomt --help                            # all options
```

Exit status: `0` valid, `1` invalid, `2` usage or I/O error. The [`examples/`](examples) directory walks through the language from a midpoint to user-defined methods, multi-output methods, assertions and the classic Euclid I.2 trap. The complete grammar and semantics---at the technical level---as implemented are in [`docs/FRAMEWORK.md`](docs/FRAMEWORK.md) (section 2).

Planned modes (`--prove`, `--deduce`, `--render`) are recognized but not implemented.

## Goals

| Stage | Goal | State |
|---|---|---|
| **Validate** | Decide whether a construction can exist, find forced degeneracies, report forced / partial facts, configuration types and assertion statuses | working (v0.1.x) |
| **Language (v0.2)** | Variables and algebraic solving, if-then, explicit non-degeneracy overrides, a larger standard library (Euclid's *Elements* Book I on top of it) | next |
| **Prove / deduce (v0.3)** | Forward-chaining deduction with named rules and proof trees, a proof checker, an exact (Gröbner/Wu) back-end that upgrades numerical evidence to certificates | planned |
| **Interactive replica (v0.4)** | Export realizations to HTML/SVG with draggable free points that re-solve live | planned |

The detailed list, including what was tried and rejected, is in [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Architecture

```
 .gmt text ─lexer─▶ tokens ─parser─▶ AST ─elaborator─▶ IR ─realize─▶ verdict ─report─▶ text
                                          │  imports, methods,     objects +    numeric
                                          │  types, dimensions     literals     engine
                                          └── diagnostics (shared by every stage)
```

| Module | Role |
|---|---|
| `lexer`, `parser`, `ast` | Newline-significant lexer (Unicode names), recursive-descent parser that reports *all* syntax errors |
| `elaborate`, `ir` | Name resolution, kind and dimension checking, disjunction to DNF, method expansion, imports, assertions; lowers the program to objects and literals |
| `realize` | The numerical engine: solves the figure statement by statement (analytic-Jacobian Levenberg-Marquardt, gauge and scale handling, certified roots, inequality hinges) |
| `summaries`, `certify` | Certified summaries that replace the hidden witnesses of a few stdlib methods during the search, re-verified on the full expansion |
| `facts`, `choices`, `discover` | Observed consequences, *configuration types* (order of points on forced lines, chamber signatures) and the search for rare types |
| `assertions` | Evaluation of `assert` statements, with existential witnesses and case tables |
| `methodcheck` | Self-check of every method definition (can its body be satisfied? what does it require of its arguments?) |
| `validate`, `report`, `cli` | Orchestration (branches of `||`, minimal conflicting cores), the report, the `geomt` command |
| `stdlib/` | `basic.gmt` (`perp`, `midpoint`, `between`, `beyond`) and `elements.gmt` (Euclid I.1 and I.2), written in GeoMT itself |

### Soundness: what "VALID" means

Everything GeoMT reports is based on sampled numerical realizations. `VALID` means a generic realization was found, which is strong evidence that the construction is sound. `E301` is strong evidence that it is inconsistent. *Forced* and *partial* describe the samples; a rare configuration type can be missed (more `--attempts` / `--samples`, and the built-in discovery of rare types, trade time for coverage). None of it is a proof, but an exact confirmation layer is on the roadmap.

## Repository layout

```
geomt/        the Python package (engine, CLI) and stdlib/*.gmt
examples/     numbered example programs, from a midpoint to assertions
tests/        unit tests (test_*.py) and the two program corpora (tests/corpus/)
tools/        run_corpus.py, corpus_snapshot.py, certify_summaries.py
docs/         framework (design and semantics), roadmap
.github/      CI workflows, issue and pull-request templates
```

## Tests and continuous integration

Tests live in two layers, and both run automatically on GitHub on every push to `main` and on every pull request (`.github/workflows/`):

| Workflow | What it runs |
|---|---|
| `tests.yml` | `pytest` (unit tests and the fast regression programs) on the oldest and newest supported Python, plus `tools/certify_summaries.py` (every method summary against its stdlib body) |
| `corpus.yml` | the regression corpus with verdicts also compared with and without method summaries; then, **only if that passes**, the stress corpus |

Every corpus program starts with a header such as `// expect: VALID` or `// expect: E302|E301`, optionally `// assert: Name=forced`; the runner compares verdicts and assertion statuses against it. See [`tests/corpus/README.md`](tests/corpus/README.md). To run the same checks locally:

```bash
pip install -e ".[test]"
python -m pytest                                             # fast
python tools/run_corpus.py --tier regression --compare-summaries
python tools/run_corpus.py --tier stress                     # slow: run it after regression passes
python tools/certify_summaries.py
```

## Contributing

Bug reports, new corpus programs (especially figures GeoMT gets wrong) and engine improvements are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for the workflow, the corpus conventions, and what a change to the engine must demonstrate.

## License

GeoMT is released under the [Apache License, Version 2.0](LICENSE).

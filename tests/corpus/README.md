# GeoMT corpora

GeoMT has established a corpora containing two contrived tests, separated into tiers.

* `regression/` — deliberately simple configurations, one feature or one failure mode each (syntax and static errors, every diagnostic code, classical constructions, degenerate and impossible figures, inequalities, absolute lengths, assertions). These are expected to run fast; a few seconds in total per dozen programs. Their job is feature testing and regression detection: when something breaks, the file name says what.
* `stress/` — complex configurations\*. Their job is to stress the realization engine (long method chains, absolute lengths on late-born objects, redundant statements, assertions about derived quantities). They are only worth running once the regression tier passes with flying colors: `python tools/run_corpus.py --tier all` runs `regression` first and skips `stress` if anything in it failed.

Header of every program (first comment lines):
```text
// expect: VALID | E301 | E302|E301        accepted verdicts (error codes are matched by membership)
// assert: Name=forced, Other=partial     (optional) the resolved status of each named assertion
// why: one sentence
```
`MANIFEST.tsv` lists file, expected verdict and category per tier.  Helper modules for import tests (`mod_*.gmt`) live
next to the programs that import them (a tier directory is the module search path of its programs).

Commands:
```
python tools/run_corpus.py                        # regression tier
python tools/run_corpus.py --tier all             # regression, then stress if regression passed completely
python tools/run_corpus.py --compare-summaries    # every verdict must agree with and without method summaries
GEOMT_FULL_CORPUS=1 python -m pytest tests       # includes the slow regression programs and the stress tier
```
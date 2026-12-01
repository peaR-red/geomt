# Contributing to GeoMT

Thank you for your interest. GeoMT is an alpha-stage project: the language is still changing, so for anything bigger than a bug fix or a corpus program, please **open an issue first** and describe what you want to change.

## Ways to help

* **Report a figure GeoMT gets wrong.** The most valuable report is a small `.gmt` program, the command you ran (with `--seed` if you changed it), what GeoMT said, and what you expected. A false `E301`/`E302` on a valid construction, a missed configuration type, or a crash is a bug.
* **Add a corpus program.** See [Corpus programs](#corpus-programs).
* **Improve the engine, the standard library or the technical documentation.** Check the [roadmap](docs/ROADMAP.md) for what is wanted.

## Development setup

```bash
git clone <your fork's URL>
cd geomt
pip install -e ".[test]"
python -m pytest
```

Python 3.9 or newer is supported; the only runtime dependency is NumPy. Read the [technical framework](docs/FRAMEWORK.md) before touching the engine, since it documents the pipeline, the language as implemented, and why the realization engine works the way it does.

## Checks that must pass

The same checks run on GitHub for every push to `main` and every pull request.

```bash
python -m pytest                                              # unit tests + fast regression programs
python tools/certify_summaries.py                             # method summaries still match the stdlib
python tools/run_corpus.py --tier regression --compare-summaries
python tools/run_corpus.py --tier stress                      # slow; only meaningful once regression passes
```

Run the tiers one after the other and read the regression result first. A regression failure usually explains most stress failures. For a change that touches the search, do not rely on seed 0 alone (`--seeds 0 1 2 3`).

## Corpus programs

`tests/corpus/regression/` holds deliberately simple programs, one feature or one failure mode each. `tests/corpus/stress/` holds complex, contrived figures. Details are in
[`tests/corpus/README.md`](tests/corpus/README.md). In short:

1. Name the file `NNN_short_description.gmt` with the next free number, and the name should say what breaks when it fails.
2. Start it with the header comments the runner reads:

   ```
   // expect: VALID                       (or E301, or E302|E301; codes are matched by membership)
   // assert: MyAssertion=forced          (optional: expected status of each named assertion)
   // why: one sentence
   ```

3. Add a line to the tier's `MANIFEST.tsv` (`file`, expected verdict, category).
4. Helper modules for import tests are named `mod_*.gmt` and live next to the programs that import them.

A corpus program that currently fails because of a known limitation is still welcome: say so in the issue or pull request and link it to the matching entry in the roadmap.

## Changing the engine

GeoMT's verdicts are currently numerical, so a change that looks harmless can flip a verdict on some seed. A pull request that changes the engine should show:

* the regression tier passes, then the stress tier passes (both on seed 0, and on several seeds if the change touches the search);
* for a change that is meant to be behaviour-preserving (speed, refactoring), a snapshot comparison:

  ```bash
  python tools/corpus_snapshot.py before.json --tier all      # on the base commit
  python tools/corpus_snapshot.py after.json  --tier all      # on your branch
  python tools/corpus_snapshot.py --diff before.json after.json
  ```

  The diff must list no change in verdict, assertion status or degrees of freedom;
* a test or corpus program for every bug fixed or behaviour added;
* a note in `docs/FRAMEWORK.md` (and `docs/ROADMAP.md` when it closes or opens an item) if the semantics, a diagnostic code or the engine's behaviour changed.

## Pull request workflow

1. Fork the repository.
2. Create a branch for your change: `git switch -c short-description`.
3. Make the change, run the checks above, and commit with a message that says *what* and *why*.
4. Push the branch and open a pull request against `main`.
5. Keep the pull request focused: one change per pull request is easier to review.

## Style

* Follow the existing code: plain Python, and type hints where they already exist. Code comments are not necessary.
* No new runtime dependencies without discussion.
* Diagnostics are part of the interface: new ones get a code, an entry in the table in `docs/FRAMEWORK.md` (section 4) and a corpus program.

## License

GeoMT is licensed under the [Apache License 2.0](LICENSE). By submitting a contribution you agree that it is licensed under the same terms (Section 5 of the license); there is no separate contributor agreement.

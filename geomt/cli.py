from __future__ import annotations
import argparse, os, sys

from . import __version__
from .report import build_report, render_diag
from .validate import validate


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="geomt", description="GeoMT: Geometry-based Multi-purpose Tool")
    ap.add_argument("input", help="GeoMT program (.gmt)")
    mode = ap.add_argument_group("modes (default: --validate)")
    mode.add_argument("--validate", action="store_true", help="check the construction and write a report")
    mode.add_argument("--prove", action="store_true", help="[planned] prove / check proofs of statements")
    mode.add_argument("--deduce", action="store_true", help="[planned] geometric deduction")
    mode.add_argument("--render", action="store_true", help="[planned] interactive replica of the configuration")
    ap.add_argument("-o", "--report", metavar="FILE", help="report path (default: <input>.report.txt)")
    ap.add_argument("--report-detail", choices=("brief", "normal", "full"), default="normal",
                    help="how much of the long lists of the report's realization section is printed "
                         "(normal: 60 facts, 15 order lines, 10 issues; full: everything)")
    ap.add_argument("--report-limit", type=int, metavar="N",
                    help="cap every list of the realization section at N entries (overrides --report-detail)")
    ap.add_argument("--no-report", action="store_true", help="do not write a report file")
    ap.add_argument("-I", dest="paths", action="append", default=[], metavar="DIR", help="module search directory")
    ap.add_argument("--seed", type=int, default=0, help="random seed for the realization engine")
    ap.add_argument("--attempts", type=int, default=48, help="random restarts per branch")
    ap.add_argument("--samples", type=int, default=12, help="distinct realizations to collect per branch")
    ap.add_argument("--time-limit", type=float, default=300.0, metavar="SEC", help="stop the realization after SEC seconds (0 = no limit)")
    ap.add_argument("--no-choices", action="store_true", help="skip the configuration-type analysis")
    ap.add_argument("--no-discovery", action="store_true",
                    help="do not search for rare configuration types (flip moves from the sampled realizations)")
    ap.add_argument("--paths", dest="track_paths", action="store_true",
                    help="try to join the sampled realizations by numerical path tracking (connected families, walls)")
    ap.add_argument("--no-summaries", action="store_true",
                    help="search every scratch object of every method call (no certified method summaries)")
    ap.add_argument("-q", "--quiet", action="store_true", help="only print errors")
    ap.add_argument("--version", action="version", version=f"geomt {__version__}")
    a = ap.parse_args(argv)

    for flag in ("prove", "deduce", "render"):
        if getattr(a, flag):
            print(f"geomt: --{flag} is planned but not implemented yet (see ROADMAP.md)", file=sys.stderr)
            return 2
    if not os.path.isfile(a.input):
        print(f"geomt: cannot read '{a.input}'", file=sys.stderr)
        return 2

    val = validate(a.input, a.paths, a.seed, a.attempts, a.samples, not a.no_choices, a.time_limit,
                   not a.no_summaries, not a.no_discovery, a.track_paths)
    for d in val.diags.items:
        if a.quiet and d.severity != "error":
            continue
        print(render_diag(d, val.sources) + "\n", file=sys.stderr)
    if not a.no_report:
        out = a.report or os.path.splitext(a.input)[0] + ".report.txt"
        with open(out, "w", encoding="utf-8") as f:
            f.write(build_report(val, a.report_detail, a.report_limit))
        if not a.quiet:
            print(f"report written to {out}")
    print(f"{a.input}: {val.verdict}")
    return 0 if val.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())

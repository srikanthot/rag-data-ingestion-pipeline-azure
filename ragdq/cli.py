"""Command line.

python -m ragdq.cli generate            # write the sample (messy) document drop to data/inbox
python -m ragdq.cli run                 # reconcile, extract, check, gate, publish, report
python -m ragdq.cli run --fail-on critical   # exit 1 if critical issues exist (CI gate)
python -m ragdq.cli report              # print the latest report as Markdown
python -m ragdq.cli history             # issue counts per run
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date

from ragdq.config import get_settings


def cmd_generate(args) -> None:
    from ragdq.synth.generate_corpus import generate_corpus

    for p in generate_corpus(get_settings().inbox):
        print("wrote", p)


def cmd_run(args) -> None:
    from ragdq.pipeline import run

    s = get_settings()
    as_of = date.fromisoformat(args.as_of) if args.as_of else None
    report = run(s, as_of)
    r, sm = report["reconciliation"], report["summary"]
    print(
        f"run {report['run_id']}: +{len(r['added'])} added, ~{len(r['changed'])} changed, "
        f"-{len(r['deleted'])} deleted, ={len(r['unchanged'])} unchanged"
    )
    for d in report["decisions"].values():
        held = f", {len(d['held_chunks'])} held" if d["held_chunks"] else ""
        print(
            f"  {d['status']:<12} score {d['score']:>3}  {d['source_file']}  ({len(d['published_chunks'])} chunks{held})"
        )
    print(
        f"issues: {sm['issues']['critical']} critical, {sm['issues']['warning']} warning, {sm['issues']['info']} info "
        f"| published {sm['published_chunks']} chunks -> {s.published_path}"
    )
    print(f"report: {s.runs_dir / 'latest.html'}")
    if args.fail_on == "critical" and sm["issues"]["critical"]:
        sys.exit(1)
    if args.fail_on == "warning" and (sm["issues"]["critical"] or sm["issues"]["warning"]):
        sys.exit(1)


def cmd_report(args) -> None:
    from ragdq.report import to_markdown

    path = get_settings().runs_dir / "latest.json"
    if not path.exists():
        raise SystemExit("no runs yet: run `python -m ragdq.cli run`")
    print(to_markdown(json.loads(path.read_text())))


def cmd_history(args) -> None:
    from ragdq.pipeline import history

    for h in history(get_settings()):
        print(
            f"{h['run_at']}  {h['run_id']}  critical={h['critical']} warning={h['warning']} published={h['published_chunks']}"
        )


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    ap = argparse.ArgumentParser(prog="ragdq", description="Data-quality gated ingestion for RAG")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate").set_defaults(func=cmd_generate)
    r = sub.add_parser("run")
    r.add_argument("--fail-on", choices=["none", "critical", "warning"], default="none")
    r.add_argument("--as-of", help="evaluate freshness as of this date (YYYY-MM-DD)")
    r.set_defaults(func=cmd_run)
    sub.add_parser("report").set_defaults(func=cmd_report)
    sub.add_parser("history").set_defaults(func=cmd_history)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()

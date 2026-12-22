"""Self-contained HTML and Markdown quality reports (no template engine)."""

from __future__ import annotations

import html
from pathlib import Path

_STATUS_COLOR = {"published": "#1b7f3b", "quarantined": "#b42318", "duplicate": "#9a6700", "superseded": "#57606a"}
_SEV_COLOR = {"critical": "#b42318", "warning": "#9a6700", "info": "#57606a"}


def _e(x) -> str:
    return html.escape(str(x if x is not None else "-"))


def write_html(report: dict, path: Path) -> Path:
    s = report["summary"]
    rows_docs = "".join(
        f"<tr><td>{_e(d['source_file'])}</td><td>{_e(d['doc_id'])}</td><td>{_e(d['revision'])}</td>"
        f"<td style='color:{_STATUS_COLOR.get(d['status'], '#000')};font-weight:600'>{_e(d['status'])}</td>"
        f"<td>{d['score']}</td><td>{len(d['published_chunks'])}</td><td>{len(d['held_chunks'])}</td>"
        f"<td>{_e('; '.join(d['reasons']))}</td></tr>"
        for d in report["decisions"].values()
    )
    rows_issues = "".join(
        f"<tr><td style='color:{_SEV_COLOR[i['severity']]};font-weight:600'>{_e(i['severity'])}</td>"
        f"<td>{_e(i['check'])}</td><td>{_e(i['source_file'] or i['doc_id'] or 'corpus')}</td><td>{_e(i['message'])}</td></tr>"
        for i in sorted(report["issues"], key=lambda i: ["critical", "warning", "info"].index(i["severity"]))
    )
    r = report["reconciliation"]
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Knowledge base quality report {_e(report["run_id"])}</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:32px;color:#1f2328}}
h1{{font-size:22px}} table{{border-collapse:collapse;width:100%;margin:12px 0 28px;font-size:13px}}
th,td{{border:1px solid #d0d7de;padding:6px 8px;text-align:left;vertical-align:top}} th{{background:#f6f8fa}}
.cards{{display:flex;gap:12px;flex-wrap:wrap}} .card{{border:1px solid #d0d7de;border-radius:8px;padding:12px 16px;min-width:140px}}
.card b{{display:block;font-size:22px}}
</style></head><body>
<h1>Knowledge base quality report</h1>
<p>Run <code>{_e(report["run_id"])}</code> at {_e(report["run_at"])}. Reconciliation: {len(r["added"])} added,
{len(r["changed"])} changed, {len(r["deleted"])} deleted, {len(r["unchanged"])} unchanged.</p>
<div class="cards">
<div class="card"><b>{s["documents"]}</b>source files</div>
<div class="card"><b>{s["by_status"].get("published", 0)}</b>published</div>
<div class="card"><b>{s["by_status"].get("quarantined", 0)}</b>quarantined</div>
<div class="card"><b>{s["issues"]["critical"]}</b>critical issues</div>
<div class="card"><b>{s["issues"]["warning"]}</b>warnings</div>
<div class="card"><b>{s["published_chunks"]}</b>chunks published</div>
<div class="card"><b>{s["held_chunks"]}</b>chunks held</div>
</div>
<h2>Documents</h2>
<table><tr><th>File</th><th>Doc id</th><th>Rev</th><th>Status</th><th>Score</th><th>Published</th><th>Held</th><th>Reasons</th></tr>{rows_docs}</table>
<h2>Issues</h2>
<table><tr><th>Severity</th><th>Check</th><th>Where</th><th>Message</th></tr>{rows_issues}</table>
</body></html>"""
    path.write_text(doc, encoding="utf-8")
    return path


def to_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        f"## Quality report `{report['run_id']}`",
        "",
        f"- Files: {s['documents']} ({', '.join(f'{k}: {v}' for k, v in sorted(s['by_status'].items()))})",
        f"- Issues: {s['issues']['critical']} critical, {s['issues']['warning']} warning, {s['issues']['info']} info",
        f"- Chunks: {s['published_chunks']} published, {s['held_chunks']} held",
        "",
        "| Severity | Check | Where | Message |",
        "|---|---|---|---|",
    ]
    for i in report["issues"]:
        where = i["source_file"] or i["doc_id"] or "corpus"
        lines.append(f"| {i['severity']} | {i['check']} | {where} | {i['message'].replace('|', '/')} |")
    return "\n".join(lines)

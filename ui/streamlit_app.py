"""Knowledge-base quality dashboard.

streamlit run ui/streamlit_app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ragdq.config import get_settings  # noqa: E402
from ragdq.pipeline import history, run  # noqa: E402

st.set_page_config(page_title="RAG Data Quality", page_icon="🧹", layout="wide")
S = get_settings()
STATUS_ICON = {"published": "🟢", "quarantined": "🔴", "duplicate": "🟡", "superseded": "⚪"}

st.sidebar.title("🧹 RAG Data Quality")
st.sidebar.caption(f"Inbox: `{S.inbox}` · publish target: **{S.publish_target}**")

if st.sidebar.button("Load sample document drop", use_container_width=True):
    from ragdq.synth.generate_corpus import generate_corpus

    with st.spinner("Writing sample PDFs..."):
        generate_corpus(S.inbox)
    st.sidebar.success("Sample PDFs written to the inbox")

uploads = st.sidebar.file_uploader("Add PDFs to the inbox", type=["pdf"], accept_multiple_files=True)
if uploads:
    S.inbox.mkdir(parents=True, exist_ok=True)
    for f in uploads:
        (S.inbox / Path(f.name).name).write_bytes(f.getvalue())
    st.sidebar.success(f"{len(uploads)} file(s) added")

if st.sidebar.button("Run pipeline", type="primary", use_container_width=True):
    try:
        with st.spinner("Reconciling, extracting (OCR where needed), checking and gating..."):
            run(S)
    except FileNotFoundError as exc:
        st.sidebar.error(str(exc))

latest = S.runs_dir / "latest.json"
if not latest.exists():
    st.info("No runs yet. Load the sample document drop, then press **Run pipeline**.")
    st.stop()

report = json.loads(latest.read_text())
sm, recon = report["summary"], report["reconciliation"]

st.title("Knowledge base quality")
st.caption(
    f"Run `{report['run_id']}` · {report['run_at']} · reconciliation: "
    f"+{len(recon['added'])} added, ~{len(recon['changed'])} changed, -{len(recon['deleted'])} deleted, "
    f"={len(recon['unchanged'])} unchanged"
)
c = st.columns(6)
c[0].metric("Source files", sm["documents"])
c[1].metric("Published", sm["by_status"].get("published", 0))
c[2].metric("Quarantined", sm["by_status"].get("quarantined", 0))
c[3].metric("Critical issues", sm["issues"]["critical"])
c[4].metric("Warnings", sm["issues"]["warning"])
c[5].metric("Chunks published / held", f"{sm['published_chunks']} / {sm['held_chunks']}")

docs_tab, issues_tab, conflicts_tab, chunks_tab, history_tab = st.tabs(
    ["Documents", "Issues", "Conflicts", "Published chunks", "Run history"]
)

with docs_tab:
    rows = [
        {
            "status": f"{STATUS_ICON.get(d['status'], '')} {d['status']}",
            "file": d["source_file"],
            "doc id": d["doc_id"],
            "rev": d["revision"],
            "score": d["score"],
            "published": len(d["published_chunks"]),
            "held": len(d["held_chunks"]),
            "reasons": "; ".join(d["reasons"]),
        }
        for d in report["decisions"].values()
    ]
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        use_container_width=True,
        column_config={"score": st.column_config.ProgressColumn("score", min_value=0, max_value=100, format="%d")},
    )

with issues_tab:
    issues = pd.DataFrame(report["issues"])
    if issues.empty:
        st.success("No issues")
    else:
        sev = st.multiselect("Severity", ["critical", "warning", "info"], default=["critical", "warning"])
        checks = st.multiselect("Check", sorted(issues.check.unique()), default=sorted(issues.check.unique()))
        view = issues[issues.severity.isin(sev) & issues.check.isin(checks)]
        st.dataframe(view[["severity", "check", "source_file", "message"]], hide_index=True, use_container_width=True)
        st.bar_chart(issues.groupby(["check", "severity"]).size().unstack(fill_value=0))

with conflicts_tab:
    conflicts = [i for i in report["issues"] if i["check"] == "conflicting_values"]
    if not conflicts:
        st.success("No conflicting values between active documents")
    for i in conflicts:
        st.error(f"**{i['details']['column']}** for **{i['details']['row_key']}**")
        st.table(pd.DataFrame([{"document": k, "value": v} for k, v in i["details"]["values"].items()]))
        st.caption("These rows are held back from the index until the document owners agree on one value.")

with chunks_tab:
    if S.published_path.exists():
        pub = pd.DataFrame([json.loads(line) for line in S.published_path.open()])
        st.caption(f"{len(pub)} chunks in `{S.published_path}` (personal data redacted)")
        doc_filter = st.multiselect("Document", sorted(pub.doc_id.unique()), default=sorted(pub.doc_id.unique()))
        st.dataframe(
            pub[pub.doc_id.isin(doc_filter)][
                ["chunk_id", "doc_id", "revision", "page", "chunk_type", "extraction", "content"]
            ],
            hide_index=True,
            use_container_width=True,
        )

with history_tab:
    h = pd.DataFrame(history(S))
    if len(h):
        st.line_chart(h.set_index("run_at")[["critical", "warning", "published_chunks"]])
        st.dataframe(h, hide_index=True, use_container_width=True)
    lineage = pd.DataFrame(report["lineage"])
    st.subheader("Lineage")
    st.dataframe(lineage, hide_index=True, use_container_width=True)

"""Build a realistic *messy* document drop for the quality pipeline to catch.

Clean manuals (fictional "Contoso Energy") plus the defects that show up in
real shared drives:

| File                                   | Defect it carries                                   |
|----------------------------------------|-----------------------------------------------------|
| CE-DT-100 Rev C / CE-SR-210 / CE-FS-050 | none (good documents)                               |
| CE-DT-100 Rev B                        | superseded revision with different values           |
| CE-SR-210 ... copy_from_sharepoint.pdf | byte-identical duplicate under another name         |
| CE-QR-105 quick reference card         | contradicts CE-DT-100 Rev C on the 500 kVA fuse     |
| CE-FS-051 cutout checklist (scan)      | badly degraded scan, low OCR confidence             |
| CE-GN-001 crew notes                   | mojibake, broken table/figure references, personal  |
|                                        | contact details, blank page, effective 2019 (stale) |
| field_notes_scan.pdf                   | no document id or revision                          |
| CE-GN-002 switching checklist          | file name and document id disagree (CE-GN-020)      |

    python -m ragdq.synth.generate_corpus --out data/inbox
"""

from __future__ import annotations

import argparse
import io
import random
import shutil
from pathlib import Path

import pymupdf
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import LETTER
from reportlab.platypus import PageBreak, SimpleDocTemplate, Spacer

from ragdq.synth.manuals import BODY, CAPTION, H1, UTILITY, WARN, _p, _table, generate

QUICK_REF_FUSES = [
    ["kVA", "Bay-O-Net sensing fuse", "ELSP backup fuse"],
    ["300", "C10 (25 A)", "65 A"],
    ["500", "C10 (25 A)", "80 A"],  # conflicts with CE-DT-100 Rev C (C12)
    ["750", "C14 (65 A)", "125 A"],
]

CHECKLIST = [
    ["Item", "Check", "Pass criterion"],
    ["Cutout body", "Cracks or tracking", "None visible"],
    ["Fuse tube", "Erosion of bore", "Less than 10 percent"],
    ["Hinge contacts", "Burn marks", "None"],
]


def _quick_reference(path: Path) -> None:
    doc = SimpleDocTemplate(str(path), pagesize=LETTER, title="CE-QR-105 Rev A")
    doc.build(
        [
            _p(UTILITY, H1),
            _p("CE-QR-105: Pad-Mount Transformer Quick Reference Card", H1),
            _p("Revision A. Effective 2024-11-01.", BODY),
            _p("1 Fuse quick reference", H1),
            _p("Pocket card for crews. Fuse sizes for 12.47 kV pad-mounted units.", BODY),
            _p("Table 1-1 Fuse quick reference at 12.47 kV", CAPTION),
            _table(QUICK_REF_FUSES),
        ]
    )


def _crew_notes(path: Path) -> None:
    doc = SimpleDocTemplate(str(path), pagesize=LETTER, title="CE-GN-001 Rev A")
    doc.build(
        [
            _p(UTILITY, H1),
            _p("CE-GN-001: Crew Notes for Pad-Mount Switching", H1),
            _p("Revision A. Effective 2019-01-15.", BODY),
            _p("1 Notes", H1),
            _p(
                "The crewâ€™s preferred sequence is to open LBS-1 first. See Table 9-9 for torque "
                "values and Figure 7-2 for the cable routing. CafÃ© break area is next to the yard.",
                BODY,
            ),
            _p(
                "For switching questions call the crew lead Jordan Avery at 214-555-0142 or "
                "email jordan.avery@contoso-energy.example.",
                BODY,
            ),
            _p("WARNING: Verify absence of voltage before touching elbows.", WARN),
            PageBreak(),
            Spacer(1, 12),  # intentionally blank page
        ]
    )


def _degraded_scan(path: Path, seed: int = 11) -> None:
    tmp = path.with_suffix(".src.pdf")
    doc = SimpleDocTemplate(str(tmp), pagesize=LETTER, title="CE-FS-051 Rev B")
    doc.build(
        [
            _p(UTILITY, H1),
            _p("CE-FS-051: Fuse Cutout Inspection Checklist", H1),
            _p("Revision B. Effective 2024-03-01.", BODY),
            _p("1 Inspection", H1),
            _p("Inspect porcelain cutouts annually from the ground with binoculars.", BODY),
            _p("Table 1-1 Cutout inspection checklist", CAPTION),
            _table(CHECKLIST),
        ]
    )
    rnd = random.Random(seed)
    src = pymupdf.open(tmp)
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=90)  # low-resolution fax-quality scan
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
        img = img.rotate(rnd.uniform(-2.5, 2.5), fillcolor=255).filter(ImageFilter.GaussianBlur(1.3))
        px = img.load()
        for _ in range(9000):
            px[rnd.randrange(img.width), rnd.randrange(img.height)] = rnd.choice([0, 90, 160])
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, stream=buf.getvalue())
    out.save(path)
    src.close()
    tmp.unlink()


def _mislabeled(path: Path) -> None:
    doc = SimpleDocTemplate(str(path), pagesize=LETTER, title="CE-GN-020 Rev A")
    doc.build(
        [
            _p(UTILITY, H1),
            _p("CE-GN-020: Pad-Mount Switching Checklist", H1),
            _p("Revision A. Effective 2025-08-01.", BODY),
            _p("1 Checklist", H1),
            _p(
                "Confirm the switching order is approved. Verify the load-break switch positions before operating.",
                BODY,
            ),
        ]
    )


def _no_metadata(path: Path) -> None:
    doc = SimpleDocTemplate(str(path), pagesize=LETTER)
    doc.build(
        [
            _p("Field notes", H1),
            _p("Transformer at the north yard was humming loudly after the storm. Checked oil level, OK.", BODY),
        ]
    )


def generate_corpus(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = generate(out, include_legacy=True)
    dup = out / "CE-SR-210_RevA_copy_from_sharepoint.pdf"
    shutil.copyfile(out / "CE-SR-210_RevA_relay_breaker_maintenance.pdf", dup)
    extra = {
        "CE-QR-105_RevA_quick_reference_card.pdf": _quick_reference,
        "CE-GN-001_RevA_crew_notes.pdf": _crew_notes,
        "CE-FS-051_RevB_cutout_checklist_SCANNED.pdf": _degraded_scan,
        "field_notes_scan.pdf": _no_metadata,
        "CE-GN-002_RevA_switching_checklist.pdf": _mislabeled,
    }
    for name, build in extra.items():
        build(out / name)
        paths.append(out / name)
    return [*paths, dup]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data/inbox")
    for p in generate_corpus(Path(ap.parse_args().out)):
        print("wrote", p)


if __name__ == "__main__":
    main()

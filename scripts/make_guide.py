"""Build data/guest-guide.pdf from scripts/guide_content.py (one section per page).

Run: uv run --group tools python scripts/make_guide.py
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from guide_content import PAGES

OUT = Path(__file__).parent.parent / "data" / "guest-guide.pdf"


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 9)
    canvas.drawString(72, 40, "Casa Amendoeira guest guide (fictional, for a demo)")
    canvas.drawRightString(A4[0] - 72, 40, f"Page {doc.page}")
    canvas.restoreState()


def main():
    styles = getSampleStyleSheet()
    story = []
    for i, (title, body) in enumerate(PAGES):
        story.append(Paragraph(title, styles["Title"] if i == 0 else styles["Heading1"]))
        story.append(Spacer(1, 12))
        for line in body.strip().splitlines():
            story.append(Paragraph(line, styles["BodyText"]))
            story.append(Spacer(1, 6))
        if i < len(PAGES) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(str(OUT), pagesize=A4, title="Casa Amendoeira guest guide").build(
        story, onFirstPage=footer, onLaterPages=footer
    )
    print(f"Wrote {OUT} ({len(PAGES)} pages)")


if __name__ == "__main__":
    main()

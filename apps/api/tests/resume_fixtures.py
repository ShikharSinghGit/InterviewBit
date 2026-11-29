"""Builders for test resume files and scripted AI responses (fictional data only)."""

from __future__ import annotations

import io
import json
import zipfile

import docx

from app.ai.types import LLMRequest

RESUME_LINES = [
    "Senior Frontend Engineer with 8 years of experience.",
    "Acme Corp, 2021 - present",
    "Led migration of a React 16 SPA to Next.js App Router, cutting LCP by 40%.",
    "Built a design system in TypeScript used by 12 teams.",
    "Beta Ltd, 2017 - 2021",
    "Built REST integrations in Node.js and Express for payment providers.",
    "Wrote Jest and Playwright tests for the checkout flow.",
    "Skills: React, Next.js, TypeScript, Node.js, GraphQL, AWS, Docker, Kubernetes, Python",
]


def make_docx(lines: list[str] = RESUME_LINES) -> bytes:
    document = docx.Document()
    for line in lines:
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def make_pdf(lines: list[str] = RESUME_LINES) -> bytes:
    """Minimal valid single-page PDF with real text (no extra dependencies)."""

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content = (
        "BT /F1 10 Tf 40 800 Td 14 TL " + " ".join(f"({esc(line)}) '" for line in lines) + " ET"
    )
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return out


def make_zip_bomb() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "0" * (30 * 1024 * 1024))
    return buf.getvalue()


PROFILE = {
    "headline": "Senior Frontend Engineer, 8 years",
    "summary": "Frontend engineer focused on React and Next.js.",
    "total_years_experience": 8,
    "seniority": "senior",
    "roles": [
        {
            "title": "Senior Frontend Engineer",
            "company": "Acme Corp",
            "start": "2021",
            "end": "present",
            "highlights": ["Led Next.js migration"],
            "technologies": ["React", "Next.js"],
        },
    ],
    "projects": [],
    "education": [],
    "certifications": [],
}

SKILLS = {
    "skills": [
        # verified, mentions the skill -> demonstrated
        {
            "name": "Next.js",
            "category": "frontend",
            "evidence": ["Led migration of a React 16 SPA to Next.js App Router"],
        },
        # alias of the same skill -> merged into "React"
        {
            "name": "ReactJS",
            "category": "frontend",
            "evidence": ["Led migration of a React 16 SPA to Next.js App Router"],
        },
        # hallucinated quote -> downgraded to claimed
        {
            "name": "Kubernetes",
            "category": "devops",
            "evidence": ["Ran Kubernetes clusters for 50 microservices"],
        },
        # only listed -> claimed
        {"name": "Python", "category": "language", "evidence": []},
        # quote is the skills list line -> not accepted as evidence
        {
            "name": "GraphQL",
            "category": "backend",
            "evidence": ["Skills: React, Next.js, TypeScript, Node.js, GraphQL, AWS"],
        },
    ]
}

INSIGHTS = {
    "strengths": ["Frontend architecture"],
    "knowledge_gaps": [{"area": "System design", "reason": "Not mentioned"}],
    "needs_validation": [{"skill": "Kubernetes", "reason": "Listed only"}],
    "missing_information": [{"item": "Team size", "why_it_matters": "Shows leadership scope"}],
    "suggested_roles": ["Senior Frontend Engineer"],
}


def scripted_analysis(request: LLMRequest) -> str:
    """Route the fake LLM's answer by which schema the AI service asked for."""
    title = (request.json_schema or {}).get("title")
    return json.dumps(
        {"ProfileOut": PROFILE, "SkillsOut": SKILLS, "InsightsOut": INSIGHTS}.get(
            title, {"ok": True}
        )
    )


def make_scanned_pdf(pages: int = 1) -> bytes:
    """Image-only PDF (no text layer), like a phone scan."""
    from PIL import Image, ImageDraw

    imgs = []
    for _ in range(pages):
        img = Image.new("RGB", (850, 1100), "white")
        ImageDraw.Draw(img).text((60, 60), "Senior Frontend Engineer", fill="black")
        imgs.append(img)
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


def scripted_analysis_with_ocr(request: LLMRequest) -> str:
    """Like scripted_analysis, but page images (vision/OCR calls) return the resume text."""
    if any(m.images for m in request.messages):
        return "\n".join(RESUME_LINES)
    return scripted_analysis(request)

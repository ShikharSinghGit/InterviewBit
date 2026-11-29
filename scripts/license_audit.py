# ruff: noqa: E501, S607  (dev tool: Markdown tables + calls to uv/npm on PATH)
"""License audit of RUNTIME dependencies (Python API + web production bundle).

    cd apps/api && uv run python ../../scripts/license_audit.py   # writes docs/LICENSES.md

Reads installed package metadata (no network). Classifies each license as permissive,
weak copyleft, strong copyleft or unknown, and lists everything that needs a human look.
AI models and external programs (Ollama, ComfyUI, model weights) are not packages: they are
listed in the static section at the end of the report.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API, WEB = ROOT / "apps" / "api", ROOT / "apps" / "web"

WEAK = re.compile(r"\b(LGPL|LESSER|MPL|MOZILLA|EPL|ECLIPSE|CDDL)", re.I)
STRONG = re.compile(r"\b(A?GPL|AFFERO|GENERAL PUBLIC LICENSE)", re.I)
PERMISSIVE = re.compile(
    r"\b(MIT|BSD|APACHE|ISC|PSF|PYTHON|ZLIB|UNLICENSE|0BSD|CC0|BLUEOAK|HPND|WTFPL|PostgreSQL|"
    r"Artistic|CC-BY-4\.0|BSL-1\.0|BOOST)",
    re.I,
)
# Packages whose metadata is missing/ambiguous, checked by hand: name -> (license, note).
MANUAL: dict[str, tuple[str, str]] = {
    "pypdfium2": ("Apache-2.0 OR BSD-3-Clause", "bundles PDFium (BSD-3-Clause)"),
    "kokoro-onnx": ("MIT", "LICENSE file in the wheel"),
    "espeakng-loader": ("GPL-3.0", "bundles the espeak-ng library; no license metadata"),
    "khroma": ("MIT", "license file in the package"),
}
RANK = ["permissive", "weak copyleft", "strong copyleft", "unknown"]


def _atom(text: str) -> str:
    """Classify one license name (SPDX id or a long-form name)."""
    text = text.strip()
    if not text or text.upper() in {"UNKNOWN", "NONE"}:
        return "unknown"
    if WEAK.search(text):  # before STRONG: "GNU Lesser General Public License" is weak
        return "weak copyleft"
    if STRONG.search(text):
        return "strong copyleft"
    return "permissive" if PERMISSIVE.search(text) else "unknown"


def classify(expr: str) -> str:
    """SPDX-style: 'A OR B' -> the most permissive option; 'A AND B' -> the strictest one.

    Parentheses group; a parenthesised note after a name ("Foo License (FL)") is part of it.
    Only upper-case AND/OR are operators, so "GPL v3 or later" stays one name.
    """
    tokens = re.findall(r"\(|\)|[^()\s]+", expr)
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def parse_or() -> str:
        nonlocal pos
        best = parse_and()
        while peek() == "OR":
            pos += 1
            best = min(best, parse_and(), key=RANK.index)
        return best

    def parse_and() -> str:
        nonlocal pos
        worst = parse_term()
        while peek() == "AND":
            pos += 1
            worst = max(worst, parse_term(), key=RANK.index)
        return worst

    def parse_term() -> str:
        nonlocal pos
        words: list[str] = []
        groups: list[str] = []
        while (tok := peek()) not in (None, "AND", "OR", ")"):
            if tok == "(":
                pos += 1
                start = pos
                result = parse_or()
                inner = " ".join(tokens[start:pos])
                if peek() == ")":
                    pos += 1
                groups.append(result)
                words.append(inner)
            else:
                words.append(tok)
                pos += 1
        if groups and len(words) == len(groups):  # pure "( expr )"
            return groups[0]
        return _atom(" ".join(words))

    return parse_or() if tokens else "unknown"


def python_license(dist: metadata.Distribution) -> str:
    name = dist.metadata["Name"].lower()
    if name in MANUAL:
        return MANUAL[name][0]
    expr = dist.metadata.get("License-Expression")
    if expr:
        return expr
    classifiers = [
        c.split("::")[-1].strip()
        for c in dist.metadata.get_all("Classifier") or []
        if c.startswith("License ::") and "OSI Approved" != c.split("::")[-1].strip()
    ]
    if classifiers:
        return " / ".join(classifiers)
    lic = (dist.metadata.get("License") or "").strip()
    return lic.splitlines()[0][:80] if lic else "UNKNOWN"


def note(name: str) -> str:
    return MANUAL.get(name.lower(), MANUAL.get(name, ("", "")))[1]


def python_runtime_deps() -> list[tuple[str, str, str]]:
    out = subprocess.run(
        ["uv", "export", "--no-dev", "--no-hashes", "--format", "requirements-txt", "-q"],
        cwd=API,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    wanted = {
        re.split(r"[=<>; \[]", line, maxsplit=1)[0].lower().replace("_", "-")
        for line in out.splitlines()
        if line and not line.startswith((" ", "#", "-e", "."))
    }
    rows = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name.lower().replace("_", "-") in wanted:
            rows.append((name, dist.version, python_license(dist)))
    return sorted(set(rows), key=lambda r: r[0].lower())


def node_runtime_deps() -> list[tuple[str, str, str]]:
    proc = subprocess.run(
        ["npm", "ls", "--omit=dev", "--all", "--parseable"],
        cwd=WEB,
        capture_output=True,
        text=True,
    )
    rows = set()
    for line in proc.stdout.splitlines():
        pkg = Path(line) / "package.json"
        if not pkg.is_file() or Path(line) == WEB:
            continue
        data = json.loads(pkg.read_text(encoding="utf-8"))
        lic = data.get("license") or data.get("licenses") or "UNKNOWN"
        if isinstance(lic, dict):
            lic = lic.get("type", "UNKNOWN")
        if isinstance(lic, list):
            lic = " OR ".join(x.get("type", "?") if isinstance(x, dict) else str(x) for x in lic)
        if data.get("name") in MANUAL:
            lic = MANUAL[data["name"]][0]
        rows.add((data.get("name", pkg.parent.name), data.get("version", "?"), str(lic)))
    return sorted(rows, key=lambda r: r[0].lower())


STATIC = """
## Assessment of flagged packages (reviewed 2026-11-29, re-check when this list changes)

| Package(s) | Why it's fine for InterviewReady as a hosted SaaS | Would matter if… |
|---|---|---|
| psycopg, psycopg-binary, psycopg-pool (LGPL-3.0) | Used unmodified as a library; LGPL allows use from proprietary code. | we modified psycopg itself and distributed it |
| certifi, tqdm, orjson (MPL-2.0 parts) | File-level copyleft only applies to changes to *their* files; we use them unmodified. | we patched their source files and distributed them |
| sharp / libvips (LGPL-3.0, Next.js image tooling) | Unmodified dynamic library used by Next.js; we don't use `next/image` optimisation at runtime for private images. | we shipped a modified libvips |
| elkjs (EPL-2.0 OR GPL-3.0) | Mermaid layout engine; we take the EPL-2.0 option (weak, file-level) and don't modify it. | we modified elkjs files |
| phonemizer + espeakng-loader / espeak-ng (GPL-3.0) | Text-to-speech runs on our servers; hosting (SaaS) is not distribution under GPL-3.0 (no AGPL here). | we shipped InterviewReady as desktop/on-prem software: then move TTS to a separate process/service or replace it (ADR-0008) |

No AGPL (network copyleft) components were found.

## Not packages: programs, models and data (checked by hand)

| Component | License | How we use it | Risk for a SaaS |
|---|---|---|---|
| PostgreSQL 18 | PostgreSQL License | separate server | none |
| Ollama | MIT | separate local server | none |
| qwen3:8b (Qwen3) | Apache-2.0 | default LLM | none |
| qwen2.5vl:7b (Qwen2.5-VL-7B) | Apache-2.0 | vision / OCR | none (the 3B and 72B variants have different licenses) |
| gemma3:12b (optional) | Gemma Terms of Use | bake-off only, not configured | review terms before using in production |
| Whisper large-v3-turbo (mlx-community) | MIT | speech-to-text | none |
| Kokoro-82M weights | Apache-2.0 | text-to-speech | none |
| espeak-ng (bundled via espeakng-loader) | GPL-3.0 | phonemes for Kokoro, in the API process | none while we only *host* it (SaaS); must isolate or replace before *distributing* software |
| Silero VAD v5 | MIT | browser voice detection (self-hosted asset) | none |
| ComfyUI (not installed) | GPL-3.0 | would run as a separate process over HTTP | none as a separate service |
| SDXL 1.0 base (not installed) | CreativeML OpenRAIL++-M | would generate illustrations | use-based restrictions apply (must be passed on to users) |
"""


def main() -> int:
    py, js = python_runtime_deps(), node_runtime_deps()
    lines = [
        "# Third-party license audit",
        "",
        "_Generated by `scripts/license_audit.py` from installed packages (runtime dependencies only;",
        "dev/test tools are excluded because they are not shipped or run in production)._",
        "",
    ]
    flagged = []
    for title, rows in (("Python (API + worker)", py), ("JavaScript (web, production bundle)", js)):
        counts = Counter(classify(lic) for _, _, lic in rows)
        lines += [f"## {title}: {len(rows)} packages", ""]
        lines += [f"- {k}: {v}" for k, v in sorted(counts.items())]
        lines += [
            "",
            "<details><summary>All packages</summary>",
            "",
            "| Package | Version | License | Class | Note |",
            "|---|---|---|---|---|",
        ]
        for name, ver, lic in rows:
            cls = classify(lic)
            lines.append(f"| {name} | {ver} | {lic.replace('|', '/')} | {cls} | {note(name)} |")
            if cls in ("strong copyleft", "weak copyleft", "unknown"):
                flagged.append((title.split(" ")[0], name, ver, lic, cls))
        lines += ["", "</details>", ""]
    lines += ["## Needs attention", ""]
    if flagged:
        lines += ["| Ecosystem | Package | Version | License | Class |", "|---|---|---|---|---|"]
        lines += [f"| {e} | {n} | {v} | {lic} | {c} |" for e, n, v, lic, c in flagged]
    else:
        lines.append(
            "Nothing: every runtime package is permissive or dual-licensed with a permissive option."
        )
    lines.append(STATIC)
    out = ROOT / "docs" / "LICENSES.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"Wrote {out.relative_to(ROOT)}: {len(py)} Python + {len(js)} JS packages, {len(flagged)} flagged"
    )
    for row in flagged:
        print("  FLAG", *row)
    return 0


if __name__ == "__main__":
    sys.exit(main())

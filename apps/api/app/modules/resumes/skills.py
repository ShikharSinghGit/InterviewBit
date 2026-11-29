"""Deterministic post-processing of AI output: skill normalisation, evidence verification,
prompt-injection heuristics. This is where we stop trusting the model."""

from __future__ import annotations

import re
import unicodedata

# Canonical slug -> display name. Aliases map variants to the canonical slug.
# Deliberately small; unknown skills fall back to a slugified name (catalogue grows).
CANONICAL: dict[str, str] = {
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "python": "Python",
    "java": "Java",
    "csharp": "C#",
    "cpp": "C++",
    "go": "Go",
    "rust": "Rust",
    "react": "React",
    "nextjs": "Next.js",
    "vue": "Vue",
    "angular": "Angular",
    "nodejs": "Node.js",
    "express": "Express",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "spring-boot": "Spring Boot",
    "dotnet": ".NET",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "aws": "AWS",
    "azure": "Azure",
    "gcp": "Google Cloud",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "github-actions": "GitHub Actions",
    "jenkins": "Jenkins",
    "graphql": "GraphQL",
    "rest-api": "REST APIs",
    "jest": "Jest",
    "vitest": "Vitest",
    "playwright": "Playwright",
    "pytest": "Pytest",
    "tailwind-css": "Tailwind CSS",
    "html": "HTML",
    "css": "CSS",
    "sql": "SQL",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "terraform": "Terraform",
    "kafka": "Kafka",
    "microservices": "Microservices",
    "system-design": "System Design",
}
ALIASES: dict[str, str] = {
    "js": "javascript",
    "ecmascript": "javascript",
    "es6": "javascript",
    "ts": "typescript",
    "reactjs": "react",
    "react-js": "react",
    "nextjs": "nextjs",
    "next-js": "nextjs",
    "next": "nextjs",
    "vuejs": "vue",
    "vue-js": "vue",
    "angularjs": "angular",
    "node": "nodejs",
    "node-js": "nodejs",
    "expressjs": "express",
    "express-js": "express",
    "c": "c",
    "c-sharp": "csharp",
    "c#": "csharp",
    "c++": "cpp",
    "golang": "go",
    "springboot": "spring-boot",
    "spring": "spring-boot",
    "net": "dotnet",
    "asp-net": "dotnet",
    "net-core": "dotnet",
    "postgres": "postgresql",
    "psql": "postgresql",
    "mongo": "mongodb",
    "amazon-web-services": "aws",
    "microsoft-azure": "azure",
    "google-cloud-platform": "gcp",
    "google-cloud": "gcp",
    "k8s": "kubernetes",
    "rest": "rest-api",
    "restful-apis": "rest-api",
    "rest-apis": "rest-api",
    "restful-api": "rest-api",
    "tailwind": "tailwind-css",
    "tailwindcss": "tailwind-css",
    "html5": "html",
    "css3": "css",
    "gh-actions": "github-actions",
    "apache-kafka": "kafka",
    "microservice": "microservices",
}


def slugify(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().strip()
    if text in ("c#", "c++", "f#"):
        return {"c#": "csharp", "c++": "cpp", "f#": "fsharp"}[text]
    text = text.replace(".", "").replace("#", "sharp").replace("+", "plus")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:80]


def canonicalise(name: str) -> tuple[str, str]:
    """Returns (slug, display_name)."""
    raw = name.strip()
    lowered = raw.lower()
    slug = ALIASES.get(lowered) or ALIASES.get(slugify(raw)) or slugify(raw)
    display = CANONICAL.get(slug) or (raw if raw[:1].isupper() or not raw else raw.title())
    return slug, display[:80]


# --------------------------------------------------------------------------- evidence

_NON_WORD = re.compile(r"[^a-z0-9]+")


def squash(text: str) -> str:
    """Lower-case, strip accents/punctuation/whitespace differences for robust matching."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return _NON_WORD.sub(" ", text).strip()


class EvidenceVerifier:
    """Checks that a quote the model claims to have copied really exists in the resume."""

    MIN_QUOTE_CHARS = 15
    MIN_QUOTE_WORDS = 4  # fragments like "led migration" prove nothing

    def __init__(self, resume_text: str) -> None:
        self._haystack = f" {squash(resume_text)} "

    def verify(self, quote: str) -> bool:
        needle = squash(quote)
        return (
            len(needle) >= self.MIN_QUOTE_CHARS
            and len(needle.split()) >= self.MIN_QUOTE_WORDS
            and f" {needle} " in self._haystack
        )


# --------------------------------------------------------------------------- injection

_INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts)",
    r"disregard (all |any )?(previous|prior|above)",
    r"you are (now )?(an?|the) (ai|assistant|language model|chatbot)",
    r"system prompt",
    r"(rate|score|mark) (this|the) (candidate|resume|applicant) (as )?(10|100|perfect|excellent)",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


def injection_warnings(text: str) -> list[str]:
    hits = sorted({m.group(0).strip()[:60] for m in _INJECTION_RE.finditer(text)})
    if not hits:
        return []
    return [
        "The resume contains text that looks like instructions to an AI "
        f"({'; '.join(hits[:3])}). It was treated as plain data and ignored."
    ]

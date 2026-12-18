"""Detect programming languages and frameworks of an extracted repository.

Purely static: files are listed and READ AS TEXT. Manifests (package.json, requirements.txt, pom.xml ...) are parsed
with json / regular expressions. Nothing is ever imported, compiled, installed or executed.
"""
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

# ---------------------------------------------------------------- languages
# extension -> (language, kind).  kind: programming | markup (both count in the language chart)
#                                       data | prose (listed, but not counted in the chart - like GitHub's linguist)
_EXT = {}


def _add(language, kind, *extensions):
    for ext in extensions:
        _EXT[ext] = (language, kind)


_add("Python", "programming", ".py", ".pyw", ".pyi")
_add("Jupyter Notebook", "programming", ".ipynb")
_add("JavaScript", "programming", ".js", ".mjs", ".cjs", ".jsx")
_add("TypeScript", "programming", ".ts", ".tsx", ".mts", ".cts")
_add("Java", "programming", ".java")
_add("Kotlin", "programming", ".kt", ".kts")
_add("Scala", "programming", ".scala")
_add("Groovy", "programming", ".groovy")
_add("C", "programming", ".c", ".h")
_add("C++", "programming", ".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx")
_add("C#", "programming", ".cs")
_add("Go", "programming", ".go")
_add("Rust", "programming", ".rs")
_add("PHP", "programming", ".php")
_add("Ruby", "programming", ".rb", ".rake", ".gemspec")
_add("Swift", "programming", ".swift")
_add("Objective-C", "programming", ".m", ".mm")
_add("Dart", "programming", ".dart")
_add("Lua", "programming", ".lua")
_add("Perl", "programming", ".pl", ".pm")
_add("R", "programming", ".r")
_add("Julia", "programming", ".jl")
_add("Haskell", "programming", ".hs")
_add("Elixir", "programming", ".ex", ".exs")
_add("Erlang", "programming", ".erl")
_add("Clojure", "programming", ".clj", ".cljs")
_add("Shell", "programming", ".sh", ".bash", ".zsh")
_add("PowerShell", "programming", ".ps1")
_add("Batchfile", "programming", ".bat", ".cmd")
_add("SQL", "programming", ".sql")
_add("Solidity", "programming", ".sol")
_add("Vue", "programming", ".vue")
_add("Svelte", "programming", ".svelte")
_add("Terraform", "programming", ".tf")
_add("HTML", "markup", ".html", ".htm")
_add("CSS", "markup", ".css")
_add("SCSS", "markup", ".scss")
_add("Sass", "markup", ".sass")
_add("Less", "markup", ".less")
_add("JSON", "data", ".json")
_add("YAML", "data", ".yml", ".yaml")
_add("TOML", "data", ".toml")
_add("XML", "data", ".xml")
_add("CSV", "data", ".csv")
_add("Markdown", "prose", ".md", ".markdown")
_add("Text", "prose", ".txt", ".rst")

_NAMES = {"dockerfile": ("Dockerfile", "programming"), "makefile": ("Makefile", "programming"),
          "cmakelists.txt": ("CMake", "programming"), "gemfile": ("Ruby", "programming"),
          "rakefile": ("Ruby", "programming"), "jenkinsfile": ("Groovy", "programming")}

_SHEBANG = [("python", "Python"), ("node", "JavaScript"), ("bash", "Shell"), ("sh", "Shell"), ("zsh", "Shell"),
            ("ruby", "Ruby"), ("perl", "Perl"), ("php", "PHP")]


def detect_language(rel_path: str, absolute: Optional[Path] = None, size: int = 0):
    """Return (language, kind) or (None, None)."""
    name = rel_path.rsplit("/", 1)[-1]
    lower = name.lower()
    if lower in _NAMES:
        return _NAMES[lower]
    if lower.startswith("dockerfile."):
        return "Dockerfile", "programming"
    dot = lower.rfind(".")
    if dot > 0:
        hit = _EXT.get(lower[dot:])
        if hit:
            return hit
    if dot == -1 and absolute is not None and 0 < size <= 1024 * 1024:      # extensionless script? read the first line
        try:
            with open(absolute, "rb") as fh:
                head = fh.read(80)
        except OSError:
            return None, None
        if head.startswith(b"#!"):
            first = head.split(b"\n", 1)[0].decode("utf-8", "ignore")
            for needle, language in _SHEBANG:
                if re.search(r"(?:/|\s)" + needle + r"\d*(?:\s|$)", first):
                    return language, "programming"
    return None, None


# ---------------------------------------------------------------- frameworks
# Each rule: (name, kind). Keys are dependency names as written in the manifest.
NODE_DEPS = {
    "react": ("React", "framework"), "next": ("Next.js", "framework"), "vue": ("Vue.js", "framework"),
    "nuxt": ("Nuxt", "framework"), "@angular/core": ("Angular", "framework"), "svelte": ("Svelte", "framework"),
    "@sveltejs/kit": ("SvelteKit", "framework"), "express": ("Express", "framework"),
    "@nestjs/core": ("NestJS", "framework"), "fastify": ("Fastify", "framework"), "koa": ("Koa", "framework"),
    "react-native": ("React Native", "framework"), "electron": ("Electron", "framework"),
    "gatsby": ("Gatsby", "framework"), "astro": ("Astro", "framework"), "vite": ("Vite", "tool"),
    "webpack": ("Webpack", "tool"), "tailwindcss": ("Tailwind CSS", "library"), "jest": ("Jest", "tool"),
    "vitest": ("Vitest", "tool"), "mocha": ("Mocha", "tool"), "cypress": ("Cypress", "tool"),
    "mongoose": ("Mongoose", "library"), "prisma": ("Prisma", "library"), "typeorm": ("TypeORM", "library"),
    "redux": ("Redux", "library"), "three": ("three.js", "library"), "d3": ("D3", "library"),
}
# Text manifests: (pattern, name, kind). Pattern ending in * = prefix match, otherwise whole package name.
PY_RULES = [("django", "Django", "framework"), ("flask", "Flask", "framework"), ("fastapi", "FastAPI", "framework"),
            ("tornado", "Tornado", "framework"), ("pyramid", "Pyramid", "framework"), ("streamlit", "Streamlit", "framework"),
            ("scrapy", "Scrapy", "framework"), ("celery", "Celery", "library"), ("sqlalchemy", "SQLAlchemy", "library"),
            ("pandas", "pandas", "library"), ("numpy", "NumPy", "library"), ("scikit-learn", "scikit-learn", "library"),
            ("tensorflow", "TensorFlow", "library"), ("torch", "PyTorch", "library"), ("pytest", "pytest", "tool"),
            ("pydantic", "Pydantic", "library"), ("pymongo", "PyMongo", "library")]
JAVA_RULES = [("spring-boot*", "Spring Boot", "framework"), ("org.springframework*", "Spring", "framework"),
              ("quarkus*", "Quarkus", "framework"), ("micronaut*", "Micronaut", "framework"),
              ("hibernate*", "Hibernate", "library"), ("junit*", "JUnit", "tool"), ("android*", "Android", "framework")]
PHP_RULES = [("laravel/framework", "Laravel", "framework"), ("symfony/*", "Symfony", "framework"),
             ("slim/slim", "Slim", "framework"), ("phpunit/phpunit", "PHPUnit", "tool")]
RUBY_RULES = [("rails", "Ruby on Rails", "framework"), ("sinatra", "Sinatra", "framework"), ("rspec*", "RSpec", "tool")]
GO_RULES = [("github.com/gin-gonic/gin", "Gin", "framework"), ("github.com/labstack/echo*", "Echo", "framework"),
            ("github.com/gofiber/fiber*", "Fiber", "framework"), ("github.com/gorilla/mux", "Gorilla Mux", "library")]
RUST_RULES = [("actix-web", "Actix Web", "framework"), ("rocket", "Rocket", "framework"), ("axum", "Axum", "framework"),
              ("tokio", "Tokio", "library")]
DOTNET_RULES = [("microsoft.aspnetcore*", "ASP.NET Core", "framework"), ("microsoft.net.sdk.web", "ASP.NET Core", "framework"),
                ("entityframeworkcore*", "Entity Framework Core", "library"), ("microsoft.entityframeworkcore*", "Entity Framework Core", "library")]
DART_RULES = [("flutter", "Flutter", "framework")]

TEXT_MANIFESTS = {   # file name (lower-case) or suffix -> (ecosystem label, rules)
    "requirements.txt": ("Python", PY_RULES), "pyproject.toml": ("Python", PY_RULES), "pipfile": ("Python", PY_RULES),
    "setup.py": ("Python", PY_RULES), "setup.cfg": ("Python", PY_RULES),
    "pom.xml": ("Java", JAVA_RULES), "build.gradle": ("Java", JAVA_RULES), "build.gradle.kts": ("Java", JAVA_RULES),
    "composer.json": ("PHP", PHP_RULES), "gemfile": ("Ruby", RUBY_RULES), "go.mod": ("Go", GO_RULES),
    "cargo.toml": ("Rust", RUST_RULES), "pubspec.yaml": ("Dart", DART_RULES),
}
SUFFIX_MANIFESTS = {".csproj": ("C#", DOTNET_RULES), ".fsproj": ("F#", DOTNET_RULES)}

# File-name markers: (regex on the relative path, name, kind)
FILE_MARKERS = [
    (r"(^|/)manage\.py$", "Django", "framework"), (r"(^|/)next\.config\.(js|mjs|ts)$", "Next.js", "framework"),
    (r"(^|/)angular\.json$", "Angular", "framework"), (r"(^|/)vite\.config\.(js|ts|mjs)$", "Vite", "tool"),
    (r"(^|/)tailwind\.config\.(js|ts|cjs)$", "Tailwind CSS", "library"), (r"(^|/)webpack\.config\.js$", "Webpack", "tool"),
    (r"(^|/)Dockerfile(\..+)?$", "Docker", "tool"), (r"(^|/)(docker-compose|compose)\.ya?ml$", "Docker Compose", "tool"),
    (r"^\.github/workflows/.+\.ya?ml$", "GitHub Actions", "tool"), (r"(^|/)pom\.xml$", "Maven", "tool"),
    (r"(^|/)build\.gradle(\.kts)?$", "Gradle", "tool"), (r"\.tf$", "Terraform", "tool"),
    (r"(^|/)Cargo\.toml$", "Cargo", "tool"), (r"(^|/)Gemfile$", "Bundler", "tool"),
    (r"(^|/)artisan$", "Laravel", "framework"), (r"(^|/)config/routes\.rb$", "Ruby on Rails", "framework"),
]

MAX_MANIFESTS = 40                 # monorepos: look at the first few only
MAX_MANIFEST_BYTES = 1024 * 1024


@dataclass
class Analysis:
    languages: List[dict] = field(default_factory=list)       # [{name, files, bytes, percent}] largest first
    primary_language: Optional[str] = None
    frameworks: List[dict] = field(default_factory=list)      # [{name, kind, evidence}]
    manifests: List[str] = field(default_factory=list)
    files: List[dict] = field(default_factory=list)           # [{path, size, language}]
    file_count: int = 0
    total_bytes: int = 0


def _compile(rules):
    out = []
    for pattern, name, kind in rules:
        prefix = pattern.endswith("*")
        core = re.escape(pattern.rstrip("*"))
        regex = (r"(?<![\w.\-/])" + core + (r"(?![\w.])" if prefix else r"(?![\w.\-/])"))
        out.append((re.compile(regex, re.I), name, kind))
    return out


_MARKERS = [(re.compile(p), n, k) for p, n, k in FILE_MARKERS]
_COMPILED = {id(rules): _compile(rules) for _, rules in list(TEXT_MANIFESTS.values()) + list(SUFFIX_MANIFESTS.values())}


def _read_text(path: Path) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read(MAX_MANIFEST_BYTES).decode("utf-8", "ignore")
    except OSError:
        return ""


def _add_framework(found: Dict[str, dict], name: str, kind: str, evidence: str) -> None:
    entry = found.setdefault(name, {"name": name, "kind": kind, "evidence": []})
    if evidence not in entry["evidence"] and len(entry["evidence"]) < 3:
        entry["evidence"].append(evidence)


def analyze_directory(root: Path) -> Analysis:
    """Walk an extracted repository (without following links) and summarise it."""
    root = Path(root)
    result = Analysis()
    lang_stats: Dict[str, dict] = {}
    found: Dict[str, dict] = {}
    manifests: List[tuple] = []

    for current, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(names):
            absolute = Path(current) / name
            if absolute.is_symlink() or not absolute.is_file():
                continue
            rel = absolute.relative_to(root).as_posix()
            size = absolute.stat().st_size
            language, kind = detect_language(rel, absolute, size)
            result.files.append({"path": rel, "size": size, "language": language})
            result.total_bytes += size
            if language and kind in ("programming", "markup"):
                stat = lang_stats.setdefault(language, {"name": language, "files": 0, "bytes": 0})
                stat["files"] += 1
                stat["bytes"] += size
            for pattern, fw_name, fw_kind in _MARKERS:
                if pattern.search(rel):
                    _add_framework(found, fw_name, fw_kind, rel)
            lower = name.lower()
            suffix = os.path.splitext(lower)[1]
            if (lower == "package.json" or lower in TEXT_MANIFESTS or suffix in SUFFIX_MANIFESTS
                    or re.match(r"requirements[-_.\w]*\.txt$", lower)) and len(manifests) < MAX_MANIFESTS:
                manifests.append((rel, absolute))

    result.file_count = len(result.files)

    total = sum(s["bytes"] for s in lang_stats.values())
    languages = sorted(lang_stats.values(), key=lambda s: (-s["bytes"], -s["files"], s["name"]))
    for entry in languages:
        entry["percent"] = round(100.0 * entry["bytes"] / total, 1) if total else round(100.0 / len(languages), 1)
    result.languages = languages
    result.primary_language = languages[0]["name"] if languages else None

    for rel, absolute in manifests:
        result.manifests.append(rel)
        lower = absolute.name.lower()
        if lower == "package.json":
            _scan_package_json(rel, absolute, found)
        else:
            if re.match(r"requirements[-_.\w]*\.txt$", lower):
                rules = TEXT_MANIFESTS["requirements.txt"][1]
            elif lower in TEXT_MANIFESTS:
                rules = TEXT_MANIFESTS[lower][1]
            else:
                rules = SUFFIX_MANIFESTS[os.path.splitext(lower)[1]][1]
            text = _read_text(absolute)
            for regex, fw_name, fw_kind in _COMPILED[id(rules)]:
                if regex.search(text):
                    _add_framework(found, fw_name, fw_kind, rel)

    order = {"framework": 0, "library": 1, "tool": 2}
    result.frameworks = sorted(found.values(), key=lambda f: (order.get(f["kind"], 3), f["name"].lower()))
    return result


def _scan_package_json(rel: str, absolute: Path, found: Dict[str, dict]) -> None:
    try:
        data = json.loads(_read_text(absolute))
    except ValueError:
        return                                   # broken JSON is simply ignored
    if not isinstance(data, dict):
        return
    deps = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            deps.update(section)
    for dep in deps:
        rule = NODE_DEPS.get(str(dep).lower())
        if rule:
            _add_framework(found, rule[0], rule[1], rel)


def indexable_languages() -> set:
    """Languages whose files are searched by the semantic code search (programming languages; notebooks are JSON)."""
    names = {lang for lang, kind in _EXT.values() if kind == "programming"}
    names |= {lang for lang, kind in _NAMES.values() if kind == "programming"}
    names.add("Dockerfile")
    names.discard("Jupyter Notebook")
    return names

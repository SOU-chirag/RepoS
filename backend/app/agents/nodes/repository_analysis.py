"""Repository Analysis Agent: understands ONE repository - what it is, how it is built, how to set it up, what the
maintainers ask of contributors and whether it is a healthy place to contribute.

Tools: GitHub GET (repo info, languages, README, file tree, a few manifest files, CONTRIBUTING) and, when the user has already
imported the same repository, the user's own stored copy. Nothing is cloned, installed or executed.
Conditional routing: an unsuitable repository (archived, abandoned, no open issues) is dropped and the user is asked to pick
another one (graph.route_after_analysis).
"""
import re
import tempfile
from pathlib import Path

from ...repositories.analyzer import analyze_directory
from ..prompts.analysis import SYSTEM_ANALYST, repository_prompt
from ..tools.github_tools import SAFE_PATH, valid_path
from .common import check_cancel, days_since, event, optional, toolbox

AGENT = "Repository Analysis"
MANIFESTS = ("package.json", "requirements.txt", "pyproject.toml", "pom.xml", "build.gradle", "go.mod", "Cargo.toml",
             "composer.json", "Gemfile", "setup.py")
CMD = re.compile(r"^\s*(?:\$\s*)?((?:pip3?|python3?|poetry|uv|npm|yarn|pnpm|npx|make|cargo|go|mvn|gradle|bundle|composer|pytest|"
                 r"docker|docker-compose|tox|nox)\b[^\n`]{0,100})$", re.I | re.M)
GUIDELINES = [
    ("sign-off", re.compile(r"\b(signed-off-by|DCO|developer certificate)\b", re.I)),
    ("cla", re.compile(r"\b(CLA|contributor license agreement)\b", re.I)),
    ("tests", re.compile(r"\b(add|write|include|run)\b[^.\n]{0,40}\btests?\b|\btests? (must|should) pass", re.I)),
    ("style", re.compile(r"\b(lint|linter|flake8|black|prettier|eslint|code style|coding style|style guide)\b", re.I)),
    ("branch", re.compile(r"\b(branch)\b[^.\n]{0,40}\b(name|from|off|create)\b", re.I)),
    ("discuss first", re.compile(r"\b(open an issue|discuss|talk to us|let us know)\b[^.\n]{0,50}\b(first|before)\b", re.I)),
    ("commit messages", re.compile(r"\b(conventional commits?|commit message)", re.I)),
    ("changelog", re.compile(r"\bchangelog\b", re.I)),
]


VENDORED = ("node_modules/", "vendor/", "dist/", "build/", "third_party/", "__pycache__/", ".git/")


def inspect_tree(paths: list) -> dict:
    paths = [p for p in paths if not any(("/" + p.lower()).find("/" + d) != -1 for d in VENDORED)]   # ignore vendored / build output
    lower = [p.lower() for p in paths]
    top = {}
    for p in paths:
        if "/" in p:
            top[p.split("/", 1)[0]] = top.get(p.split("/", 1)[0], 0) + 1

    def first(*candidates):
        for c in candidates:
            for p, lp in zip(paths, lower):
                if lp == c:
                    return p
        return None

    test_dirs = sorted({p.split("/")[0] for p, lp in zip(paths, lower)
                        if re.match(r"(tests?|spec|__tests__)/", lp)} | {p.rsplit("/", 1)[0] for p, lp in zip(paths, lower)
                                                                         if "/" in p and re.search(r"(^|/)(tests?|__tests__)/", lp)})[:4]
    has_tests = bool(test_dirs) or any(re.search(r"(_test\.|\.test\.|\.spec\.|^test_)", lp.rsplit("/", 1)[-1]) for lp in lower)
    manifests = sorted([p for p in paths if p.rsplit("/", 1)[-1] in MANIFESTS and SAFE_PATH.match(p) and ".." not in p.split("/")],
                       key=lambda p: (p.count("/"), p))
    return {
        "file_count": len(paths),
        "top_dirs": [d for d, _ in sorted(top.items(), key=lambda kv: -kv[1])[:10]],
        "has_tests": has_tests, "test_dirs": test_dirs,
        "has_ci": any(lp.startswith(".github/workflows/") or lp in (".travis.yml", "jenkinsfile", ".gitlab-ci.yml")
                      or lp.startswith(".circleci/") for lp in lower),
        "contributing": first("contributing.md", ".github/contributing.md", "docs/contributing.md", "contributing.rst"),
        "has_code_of_conduct": any(lp.endswith("code_of_conduct.md") for lp in lower),
        "has_pr_template": any("pull_request_template" in lp for lp in lower),
        "has_issue_templates": any(lp.startswith(".github/issue_template") for lp in lower),
        "manifests": manifests[:6],
    }


def extract_commands(text: str) -> dict:
    seen, setup, test = set(), [], []
    for m in CMD.finditer(text or ""):
        line = m.group(1).strip().rstrip("\\").strip()
        if line.lower() in seen or len(line) < 5:
            continue
        seen.add(line.lower())
        (test if re.search(r"\b(test|pytest|tox|nox|check|lint)\b", line, re.I) else setup).append(line)
    return {"setup_commands": setup[:6], "test_commands": test[:4]}


def extract_guidelines(text: str) -> list:
    out, seen = [], set()
    for raw in re.split(r"(?<=[.!?])\s+|\n", text or ""):
        line = re.sub(r"\s+", " ", raw.replace("*", "").replace("#", "")).strip(" -")
        if not 15 <= len(line) <= 400:
            continue
        for tag, pattern in GUIDELINES:
            if tag not in seen and pattern.search(line):
                seen.add(tag)
                out.append({"tag": tag, "text": line[:200]})
    return out[:8]


def readme_summary(readme: str) -> str:
    for block in re.split(r"\n\s*\n", readme or ""):
        block = block.strip()
        if not block or block.startswith(("#", "![", "[![", "<", "```", "---", "|")) or len(block) < 40:
            continue
        return re.sub(r"\s+", " ", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", block))[:300]
    return ""


def detect_frameworks(files: dict) -> dict:
    """files: {relative path: text}. Written to a throw-away folder and analysed with the Sprint 2 analyzer (static only)."""
    if not files:
        return {"frameworks": [], "manifests": []}
    with tempfile.TemporaryDirectory(prefix="repolens-agent-") as tmp:
        root = Path(tmp).resolve()
        for rel, text in files.items():
            target = (root / valid_path(rel)).resolve()
            if root not in target.parents:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        result = analyze_directory(root)
    return {"frameworks": [{"name": f["name"], "kind": f["kind"]} for f in result.frameworks], "manifests": result.manifests}


def assess(info: dict, structure: dict) -> dict:
    age = days_since(info.get("pushed_at"))
    parts = {"activity": 30 if age <= 30 else 22 if age <= 90 else 12 if age <= 180 else 5 if age <= 365 else 0,
             "contributing guide": 15 if structure["contributing"] else 0, "tests": 15 if structure["has_tests"] else 0,
             "continuous integration": 10 if structure["has_ci"] else 0, "license": 10 if info.get("license") else 0,
             "templates / code of conduct": (5 if structure["has_pr_template"] or structure["has_issue_templates"] else 0)
             + (5 if structure["has_code_of_conduct"] else 0), "open issues": 5 if info.get("open_issues", 0) > 0 else 0}
    problems = []
    if info.get("archived"):
        problems.append("The repository is archived (read-only).")
    if info.get("disabled") or not info.get("has_issues", True):
        problems.append("Issues are disabled.")
    if age > 540:
        problems.append(f"No activity for {age} days.")
    if info.get("open_issues", 0) == 0:
        problems.append("There are no open issues.")
    score = sum(parts.values())
    return {"score": score, "parts": parts, "days_since_push": age, "problems": problems,
            "suitability": "poor" if problems else "caution" if score < 45 else "good"}


def repository_analysis_node(state, config):
    check_cancel(config)
    tb = toolbox(config)
    repo = state["repo"]
    full = repo["full_name"]
    warnings = []
    info = tb.github.get_repo(full)                                    # required: failure -> retry / failed run
    languages = optional(lambda: tb.github.get_languages(full), warnings, "Languages", {})
    readme = optional(lambda: tb.github.get_readme(full), warnings, "README") or ""
    tree = optional(lambda: tb.github.get_tree(full, info["default_branch"]), warnings, "File list", {"files": [], "truncated": False})
    structure = inspect_tree([f["path"] for f in tree["files"]])
    if tree.get("truncated"):
        warnings.append("The repository is very large: only part of the file list was read.")

    manifest_files = {}
    for path in structure["manifests"][:3]:
        text = optional(lambda p=path: tb.github.get_file(full, p, info["default_branch"], 60000), warnings, f"Manifest {path}")
        if text:
            manifest_files[path] = text
        else:
            warnings.append(f"Manifest {path}: could not be read")
    found = detect_frameworks(manifest_files)

    contributing = ""
    if structure["contributing"]:
        contributing = optional(lambda: tb.github.get_file(full, structure["contributing"], info["default_branch"], 20000),
                                warnings, "CONTRIBUTING") or ""
        if not contributing and not any(w.startswith("CONTRIBUTING") for w in warnings):
            warnings.append("CONTRIBUTING: listed in the repository but could not be read")
    commands = extract_commands(contributing + "\n" + readme)
    total = sum(languages.values()) or 1
    lang_list = [{"name": n, "percent": round(100 * b / total, 1)} for n, b in sorted(languages.items(), key=lambda kv: -kv[1])[:6]]
    health = assess(info, structure)
    local = tb.local.find_by_github(full)

    analysis = {
        "full_name": full, "url": info["url"], "description": info["description"], "default_branch": info["default_branch"],
        "stars": info["stars"], "open_issues": info["open_issues"], "license": info["license"], "languages": lang_list,
        "frameworks": found["frameworks"], "manifests": found["manifests"], "structure": structure,
        "guidelines": extract_guidelines(contributing), "readme_summary": readme_summary(readme),
        "health": health, "local_copy": local, "warnings": warnings, **commands}
    analysis["ai_summary"] = tb.llm.complete(SYSTEM_ANALYST, repository_prompt({
        "full_name": full, "languages": [l["name"] for l in lang_list], "frameworks": [f["name"] for f in found["frameworks"]],
        "has_tests": structure["has_tests"], "has_contributing": bool(structure["contributing"]), "has_ci": structure["has_ci"],
        "days_since_push": health["days_since_push"], "open_issues": info["open_issues"]}, readme))

    events = [event(AGENT, f"Analysed {full}: health {health['score']}/100 ({health['suitability']}), "
                           f"{len(found['frameworks'])} frameworks/tools, {structure['file_count']} files.")]
    if local:
        events.append(event(AGENT, f"You already imported this repository as '{local['name']}' - its code will be used too."))
    update = {"stage": "repository_analysis", "analysis": analysis, "warnings": [f"{full}: {w}" for w in warnings], "events": events}
    if health["suitability"] == "poor":
        remaining = [c for c in state.get("candidates", []) if c["full_name"] != full]
        update.update({"repo_rejected": True, "repo": None, "candidates": remaining,
                       "excluded_repos": list(dict.fromkeys(state.get("excluded_repos", []) + [full]))})
        update["events"].append(event(AGENT, f"{full} is not a good place to contribute right now: " + " ".join(health["problems"]), "warn"))
    return update

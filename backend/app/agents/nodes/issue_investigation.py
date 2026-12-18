"""Issue Investigation Agent (two graph nodes: the shortlist, then the deep dive on the issue the user approved).

issue_shortlist_node
    Reads the repository's open issues (GitHub GET), drops the ones somebody is already working on (an open pull request
    mentions them), ranks the rest with the EXISTING recommendation engine (rules + TF-IDF [+ embeddings]) and offers the
    best few for human approval. Nothing usable -> the repository is dropped (routing back to the repository checkpoint).
issue_investigation_node
    Reads the full issue and its comments and extracts what a contributor needs: the files and functions it mentions, error
    messages, acceptance checklist, what maintainers said, whether someone already claimed it, how clear it is - and finds
    where in the CODE it probably lives (the user's own indexed copy if they imported the repository, otherwise the most
    relevant source files fetched from GitHub, chunked and ranked by embedding similarity).
    Conditional routing: a blocked issue (closed, assigned, linked pull request) -> pick another (graph.route_after_investigation).
"""
import re
from datetime import datetime, timezone

from ...config import settings
from ...recommender import Recommender, SemanticSimilarity
from ...repositories.analyzer import indexable_languages, detect_language
from ...semantic import embeddings
from ...semantic.text import tokens
from ...skills_data import LEVELS
from ..prompts.analysis import SYSTEM_ANALYST, issue_prompt
from .common import check_cancel, event, optional, toolbox

AGENT = "Issue Investigation"
FILE_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.(?:py|js|jsx|ts|tsx|java|kt|go|rs|rb|php|c|cc|cpp|h|hpp|cs|swift|md|rst|ya?ml|json|toml|html|css|scss|sh))(?![\w])")
IDENT_RE = re.compile(r"`([A-Za-z_][\w.]{2,60})(?:\(\))?`")
ERROR_RE = re.compile(r"\b[A-Z]\w*(?:Error|Exception)\b(?::[^\n]{0,100})?")
CHECK_RE = re.compile(r"^\s*[-*]\s*\[[ xX]\]\s*(.+)$", re.M)
REPRO_RE = re.compile(r"(steps to reproduce|to reproduce|reproduc|repro\b)", re.I)
EXPECT_RE = re.compile(r"(expected|actual|should (be|not|return|show)|instead of)", re.I)
CLAIM_RE = re.compile(r"(i('| wi)ll|i can|i'd like to|i would like to|let me|can i|may i)\b[^.\n]{0,30}\b(work on|take|fix|pick|try|tackle|handle)\b"
                      r"|\bworking on (this|it)\b", re.I)
SKIP_DIRS = ("node_modules/", "vendor/", "dist/", "build/", ".git/", "third_party/", "__pycache__/")


def real_embedder():
    """A real semantic model, or None (the offline fallback is not worth mixing into rankings)."""
    if not settings.SEMANTIC_RECOMMENDATIONS:
        return None
    try:
        emb = embeddings.get_embedder()
    except embeddings.EmbeddingUnavailable:
        return None
    return emb if emb.is_semantic else None


def _repo_for_scoring(repo: dict) -> dict:
    keys = ("full_name", "url", "description", "language", "stars", "topics", "open_issues")
    return {k: repo.get(k, "" if k in ("description", "language", "url") else [] if k == "topics" else 0) for k in keys}


# ================================================================ node 1: shortlist
def _drop_repo(state, full, reason):
    remaining = [c for c in state.get("candidates", []) if c["full_name"] != full]
    return {"stage": "issue_shortlist", "shortlist": [], "repo_rejected": True, "repo": None, "candidates": remaining,
            "excluded_repos": list(dict.fromkeys(state.get("excluded_repos", []) + [full])),
            "events": [event(AGENT, f"{full}: {reason}", "warn")]}


def issue_shortlist_node(state, config):
    check_cancel(config)
    tb = toolbox(config)
    repo, profile = state["repo"], state["profile"]
    full = repo["full_name"]
    warnings = []
    issues = tb.github.list_issues(_repo_for_scoring(repo))
    excluded = set(state.get("excluded_issues", []))
    pulls = optional(lambda: tb.github.list_open_pulls(full), warnings, "Open pull requests", [])
    referenced = {int(n) for p in pulls for n in re.findall(r"#(\d+)", p["title"] + " " + p["body"])}
    usable = [i for i in issues if i["number"] not in excluded and i["number"] not in referenced]
    skipped_claimed = len([i for i in issues if i["number"] in referenced])

    semantic = None
    embedder = real_embedder()
    if embedder and usable:
        semantic = SemanticSimilarity(embedder).scores(profile, usable)
    ranked = Recommender().recommend(profile, usable, limit=60, max_per_repo=60, semantic=semantic)
    if state.get("prefer_easier"):
        ranked = [r for r in ranked if LEVELS.get(r["difficulty"].lower(), 1) <= LEVELS.get(profile.get("experience_level", "beginner"), 0)] or ranked
    by_number = {i["number"]: i for i in usable}
    shortlist = [{"number": r["issue_number"], "title": r["issue_title"], "url": r["issue_url"], "labels": r["labels"][:6],
                  "comments": r["comments"], "difficulty": r["difficulty"], "match_score": r["match_score"], "reasons": r["reasons"][:4],
                  "skills_to_learn": r["skills_to_learn"], "summary": (by_number[r["issue_number"]].get("body") or "")[:240],
                  "updated_at": r["issue_updated_at"]} for r in ranked[: settings.AGENT_MAX_SHORTLIST]]
    if not shortlist:
        reason = ("no open issue is free (all are taken, or linked to pull requests)." if issues
                  else "it has no open, unassigned issues.")
        out = _drop_repo(state, full, reason)
        out["warnings"] = [f"{full}: {w}" for w in warnings]
        return out
    note = f" ({skipped_claimed} skipped: a pull request already addresses them)" if skipped_claimed else ""
    easier = " Looking for easier issues." if state.get("prefer_easier") else ""
    return {"stage": "issue_shortlist", "shortlist": shortlist, "repo_rejected": False, "investigation": {}, "skill_gap": {}, "plan": {},
            "issue": None, "plan_status": "draft", "warnings": [f"{full}: {w}" for w in warnings],
            "events": [event(AGENT, f"Ranked {len(usable)} open issues of {full}; offering the best {len(shortlist)}.{note}{easier}")]}


# ================================================================ node 2: investigation
def extract_signals(text: str) -> dict:
    files, seen = [], set()
    for m in FILE_RE.finditer(text):
        f = m.group(1)
        if f.lower() in seen or f.lower().startswith(("http", "www.")):
            continue
        seen.add(f.lower())
        files.append(f)
    idents = []
    for m in IDENT_RE.finditer(text):
        name = m.group(1)
        if (("_" in name or "." in name or re.search(r"[a-z][A-Z]", name) or "(" in m.group(0)) and name not in idents
                and not FILE_RE.fullmatch(name)):
            idents.append(name)
    return {"files": files[:8], "identifiers": idents[:10],
            "errors": list(dict.fromkeys(m.group(0).strip()[:160] for m in ERROR_RE.finditer(text)))[:3],
            "checklist": [c.strip()[:140] for c in CHECK_RE.findall(text)][:6],
            "has_repro": bool(REPRO_RE.search(text)), "has_expected": bool(EXPECT_RE.search(text)),
            "linked_issues": sorted({int(n) for n in re.findall(r"#(\d+)", text)})[:8]}


def clarity(issue: dict, signals: dict, maintainer_notes: list) -> dict:
    score, missing = 0, []
    if len(issue["body"]) >= 150:
        score += 25
    else:
        missing.append("a detailed description")
    if signals["has_repro"]:
        score += 20
    else:
        missing.append("steps to reproduce")
    if signals["has_expected"]:
        score += 10
    else:
        missing.append("expected behaviour")
    if signals["files"] or signals["identifiers"]:
        score += 20
    else:
        missing.append("a pointer to the affected file or function")
    if maintainer_notes:
        score += 15
    if signals["checklist"]:
        score += 10
    if any(l.lower() in ("good first issue", "good-first-issue", "help wanted", "help-wanted") for l in issue["labels"]):
        score += 10
    return {"score": min(100, score), "label": "clear" if score >= 60 else "ok" if score >= 35 else "unclear", "missing": missing}


def pick_files(paths: list, signals: dict, query_tokens: set, limit: int) -> list:
    """Which source files of the repository are worth reading? Named in the issue first, then by word overlap with the path."""
    wanted = indexable_languages()
    named = [f.lower() for f in signals["files"]]
    scored = []
    for p in paths:
        lp = p["path"].lower()
        if any(d in lp for d in SKIP_DIRS) or p.get("size", 0) > settings.AGENT_MAX_FILE_BYTES * 3 or ".min." in lp:
            continue
        language, _ = detect_language(p["path"])
        if language not in wanted:
            continue
        score = 0
        for n in named:
            if lp == n or lp.endswith("/" + n):
                score += 12
            elif lp.rsplit("/", 1)[-1] == n.rsplit("/", 1)[-1]:
                score += 8
        overlap = len(query_tokens & set(tokens(lp.replace("/", " ").replace("_", " ").replace(".", " "))))
        score += min(6, 2 * overlap)
        if re.search(r"(^|/)(tests?|__tests__)/|_test\.|\.test\.|\.spec\.", lp) and "test" not in query_tokens:
            score -= 3
        if score > 0:
            scored.append((score, p["path"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [path for _, path in scored[:limit]]


def locate_code(tb, state, issue, signals, warnings):
    analysis = state["analysis"]
    full, query = analysis["full_name"], f"{issue['title']}. {issue['body'][:600]}"
    local = analysis.get("local_copy")
    if local and local.get("indexed"):
        found = tb.code.search_my_code(query, [local["id"]], limit=5)
        if found:
            return found, "local", [h["path"] for h in found]
    tree = optional(lambda: tb.github.get_tree(full, analysis["default_branch"]), warnings, "File list", {"files": []})
    paths = pick_files(tree["files"], signals, set(tokens(query)), settings.AGENT_MAX_FILES_FETCHED)
    files = []
    for path in paths:
        text = optional(lambda p=path: tb.github.get_file(full, p, analysis["default_branch"]), warnings, f"File {path}")
        if text:
            files.append({"path": path, "content": text})
    if not files:
        return [], "none", []
    return tb.code.rank_remote_files(query, files, signals["identifiers"], limit=5), "remote", paths


def issue_investigation_node(state, config):
    check_cancel(config)
    tb = toolbox(config)
    chosen, full = state["issue"], state["analysis"]["full_name"]
    warnings = []
    issue = tb.github.get_issue(full, chosen["number"])
    comments = optional(lambda: tb.github.get_issue_comments(full, chosen["number"]), warnings, "Comments", [])
    text = issue["title"] + "\n" + issue["body"] + "\n" + "\n".join(c["body"] for c in comments)
    signals = extract_signals(text)
    notes = [{"author": c["author"], "text": c["body"][:400]} for c in comments if c["association"] in ("OWNER", "MEMBER", "COLLABORATOR")][:2]
    cl = clarity(issue, signals, notes)

    evidence, claimed = [], False
    for c in comments:
        if c["author"] != issue["author"] and CLAIM_RE.search(c["body"]):
            claimed = True
            evidence.append(f"{c['author']} wrote: \"{c['body'][:100].strip()}\"")
    blocker = None
    if issue["state"] != "open":
        blocker = "the issue is closed"
    elif issue["is_pull_request"]:
        blocker = "it is a pull request, not an issue"
    elif issue["assignees"]:
        blocker = "it is assigned to " + ", ".join(issue["assignees"])
    claim = {"status": "blocked" if blocker else "possibly_claimed" if claimed else "open", "evidence": evidence[:3]}

    relevant, source, considered = locate_code(tb, state, issue, signals, warnings)
    sentences = re.split(r"(?<=[a-z)\]][.!?])\s+(?=[A-Z])", re.sub(r"\s+", " ", re.sub(r"[#*`>_\-\[\]]", " ", issue["body"])).strip())
    summary = f"#{issue['number']} {issue['title']}. " + " ".join(s for s in sentences[:2] if s)[:300]
    mentions = signals["files"][:3] + signals["identifiers"][:3]
    ai = tb.llm.complete(SYSTEM_ANALYST, issue_prompt(state["profile"], {"number": issue["number"], "title": issue["title"],
                         "labels": issue["labels"], "clarity": cl["score"], "missing": cl["missing"], "mentions": mentions}, issue["body"]))
    investigation = {"issue": {k: issue[k] for k in ("number", "title", "url", "labels", "author", "state", "comments", "created_at", "updated_at")},
                     "problem_summary": summary.strip(), "signals": signals, "clarity": cl, "maintainer_notes": notes, "claim": claim,
                     "blocker": blocker, "relevant_code": relevant, "code_source": source, "files_considered": considered,
                     "difficulty": chosen.get("difficulty"), "ai_summary": ai, "reroute": False}
    events = [event(AGENT, f"Investigated #{issue['number']}: clarity {cl['label']} ({cl['score']}/100), "
                           f"{len(relevant)} relevant code locations ({source}).")]
    update = {"stage": "issue_investigation", "investigation": investigation, "warnings": [f"#{issue['number']}: {w}" for w in warnings]}
    others = [s for s in state.get("shortlist", []) if s["number"] != issue["number"]]
    if blocker and state.get("reselect_count", 0) < settings.AGENT_MAX_RESELECT and others:
        investigation["reroute"] = True
        update.update({"excluded_issues": list(dict.fromkeys(state.get("excluded_issues", []) + [issue["number"]])),
                       "reselect_count": state.get("reselect_count", 0) + 1})
        events.append(event(AGENT, f"#{issue['number']} cannot be used ({blocker}); choosing another issue.", "warn"))
    elif blocker:
        events.append(event(AGENT, f"#{issue['number']} looks blocked ({blocker}) and there is no alternative left.", "warn"))
    update["events"] = events
    return update

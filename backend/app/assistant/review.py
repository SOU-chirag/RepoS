"""Static code review: potential bugs, code smells, security problems and improvement ideas.

Pure static analysis of the STORED COPY - Python files are parsed with `ast`, other languages are checked with a few
line patterns. Nothing in the repository is imported, executed or installed. The findings are facts about the code (file,
line, rule); the optional LLM may only describe them, it never creates them.

A finding:  {id, rule, category (bug|smell|security|improvement), severity (high|medium|low), title, path, line,
             detail, suggestion}
Secrets are never echoed back: the detail only says that a value looks like a secret.
"""
import ast
import hashlib
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional

MAX_FILES = 400
MAX_FILE_BYTES = 300_000
MAX_FINDINGS = 150
MAX_PER_RULE = 12
LONG_FUNCTION_LINES = 60
MANY_PARAMETERS = 6
COMPLEXITY_LIMIT = 12
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
CATEGORIES = ("security", "bug", "smell", "improvement")

RULES = {
    # rule: (category, severity, title, suggestion)
    "eval-exec": ("security", "high", "eval()/exec() on dynamic input", "Avoid eval/exec; use ast.literal_eval, json.loads or an explicit dispatch table."),
    "shell-true": ("security", "high", "Shell command built from a string", "Pass an argument list to subprocess without shell=True and never put user input into a shell string."),
    "os-system": ("security", "medium", "os.system() call", "Use subprocess.run([...]) with an argument list instead of os.system."),
    "unsafe-deserialize": ("security", "high", "Unsafe deserialization", "Do not unpickle/yaml.load untrusted data; use json or yaml.safe_load."),
    "sql-concat": ("security", "high", "SQL query built with string formatting", "Use parameterised queries (placeholders) instead of f-strings, % or + in SQL."),
    "hardcoded-secret": ("security", "high", "Hard-coded secret", "Move the value to an environment variable / secret store and rotate it, because it is in the code history."),
    "tls-verify-off": ("security", "high", "TLS certificate verification disabled", "Remove verify=False / rejectUnauthorized: false; fix the certificate instead."),
    "debug-on": ("security", "medium", "Debug mode enabled", "Read DEBUG from the environment and keep it off in production."),
    "weak-hash": ("security", "medium", "Weak hash function (md5/sha1)", "Use hashlib.sha256 (or a password hasher such as bcrypt/scrypt/argon2 for passwords)."),
    "allowed-hosts-any": ("security", "medium", "ALLOWED_HOSTS allows every host", "List the real host names in ALLOWED_HOSTS."),
    "xss-sink": ("security", "medium", "HTML inserted without escaping", "Prefer textContent / framework escaping; sanitise anything that must be rendered as HTML."),
    "env-file-committed": ("security", "high", "An .env file is part of the repository", "Remove it from the repository, add it to .gitignore, rotate the secrets inside and commit a .env.example instead."),
    "private-key": ("security", "high", "Private key in the repository", "Remove the key, rotate it and keep keys outside version control."),
    "bare-except": ("bug", "medium", "Bare except clause", "Catch the specific exception you expect; a bare except also hides KeyboardInterrupt and real bugs."),
    "swallowed-exception": ("bug", "medium", "Exception silently ignored", "Log the exception or handle it; an empty handler makes failures invisible."),
    "mutable-default": ("bug", "medium", "Mutable default argument", "Use None as the default and create the list/dict inside the function."),
    "compare-none": ("smell", "low", "Comparison to None with ==", "Use `is None` / `is not None`."),
    "syntax-error": ("bug", "high", "File does not parse", "Fix the syntax error; this file cannot be imported."),
    "js-loose-equality": ("bug", "low", "Loose equality (== / !=)", "Use === and !== to avoid surprising type coercion."),
    "long-function": ("smell", "medium", "Very long function", "Split it into smaller functions with one clear job each."),
    "many-parameters": ("smell", "low", "Function with many parameters", "Group related parameters into an object/dataclass."),
    "complex-function": ("smell", "medium", "Function with high branching complexity", "Extract branches into helper functions or simplify the conditions."),
    "todo-comment": ("smell", "low", "TODO / FIXME left in the code", "Turn it into a tracked issue or resolve it."),
    "console-log": ("smell", "low", "console.log left in the code", "Remove debugging output or use a proper logger."),
    "missing-readme": ("improvement", "medium", "No README", "Add a README describing what the project does, how to install and run it."),
    "missing-tests": ("improvement", "medium", "No automated tests found", "Add tests for the core behaviour and run them in CI."),
    "missing-gitignore": ("improvement", "low", "No .gitignore", "Add a .gitignore so build output, virtual environments and secrets are not committed."),
    "missing-ci": ("improvement", "low", "No CI configuration", "Add a CI workflow (for example GitHub Actions) that runs the tests on every push."),
    "missing-lockfile": ("improvement", "low", "Dependencies are not pinned by a lock file", "Commit a lock file (package-lock.json, poetry.lock ...) for reproducible installs."),
    "missing-docstrings": ("improvement", "low", "Many public functions have no docstring", "Document what the public functions and classes do."),
}

_SECRET_NAME = re.compile(r"(passw(or)?d|secret|token|api[_-]?key|private[_-]?key|access[_-]?key|client[_-]?secret)", re.I)
_PLACEHOLDER = re.compile(r"(change.?me|example|your[_-]|<.*>|xxx+|\*{3,}|placeholder|dummy|todo|test|sample|env|none|null|\.\.\.)", re.I)
_SECRET_VALUE = re.compile(r"(AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})")
_SQL_WORDS = re.compile(r"\b(select|insert|update|delete)\b.*\b(from|into|set|where|values)\b", re.I | re.S)
_JS_SECRET = re.compile(r"""(?i)\b([A-Za-z_]*(passw(or)?d|secret|token|api[_-]?key)[A-Za-z_]*)\s*[:=]\s*(['"])([^'"\n]{8,})\4""")
_TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|specs|e2e)(/|$)|(^|/)(test_[^/]*|[^/]*_test\.py|[^/]*\.(test|spec)\.[jt]sx?)$", re.I)
_PY, _JS = {".py"}, {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}


def _fid(rule: str, path: str, line: int) -> str:
    return hashlib.sha1(f"{rule}|{path}|{line}".encode()).hexdigest()[:10]


def finding(rule: str, path: str, line: int = 0, detail: str = "") -> dict:
    category, severity, title, suggestion = RULES[rule]
    return {"id": _fid(rule, path, line), "rule": rule, "category": category, "severity": severity, "title": title,
            "path": path, "line": line, "detail": detail, "suggestion": suggestion}


def is_test_path(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


# ---------------------------------------------------------------- Python
def _dotted(node) -> str:
    if isinstance(node, ast.Attribute):
        return (_dotted(node.value) + "." + node.attr).lstrip(".")
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _is_const_str(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _dynamic_string(node) -> bool:
    """f-string with values, str.format, % formatting or + concatenation with a non-literal."""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)):
        return not (_is_const_str(node.left) and _is_const_str(node.right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return True
    return False


def _sql_text(node) -> str:
    parts = []
    for sub in ast.walk(node):
        if _is_const_str(sub):
            parts.append(sub.value)
    return " ".join(parts)


def _complexity(func) -> int:
    score = 1
    for node in ast.walk(func):
        if isinstance(node, (ast.If, ast.For, ast.While, ast.AsyncFor, ast.IfExp, ast.ExceptHandler, ast.With, ast.Assert)):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            score += 1 + len(node.ifs)
    return score


def review_python(path: str, source: str) -> List[dict]:
    out: List[dict] = []
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        line = getattr(exc, "lineno", 0) or 0
        return [finding("syntax-error", path, line, f"Python cannot parse this file ({exc.__class__.__name__}).")]
    testy = is_test_path(path)
    public_total = public_missing = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", node.lineno)
            length = end - node.lineno + 1
            if not testy:
                if length > LONG_FUNCTION_LINES:
                    out.append(finding("long-function", path, node.lineno, f"`{node.name}` is {length} lines long."))
                args = node.args
                n_params = len([a for a in args.posonlyargs + args.args + args.kwonlyargs if a.arg not in ("self", "cls")])
                if n_params > MANY_PARAMETERS:
                    out.append(finding("many-parameters", path, node.lineno, f"`{node.name}` takes {n_params} parameters."))
                cx = _complexity(node)
                if cx > COMPLEXITY_LIMIT:
                    out.append(finding("complex-function", path, node.lineno, f"`{node.name}` has a branching complexity of about {cx}."))
                if not node.name.startswith("_"):
                    public_total += 1
                    if not ast.get_docstring(node):
                        public_missing += 1
            for default in list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)) or (
                        isinstance(default, ast.Call) and _dotted(default.func) in ("list", "dict", "set")):
                    out.append(finding("mutable-default", path, default.lineno, f"`{node.name}` has a mutable default value."))
        elif isinstance(node, ast.ExceptHandler):
            if node.type is None:
                out.append(finding("bare-except", path, node.lineno))
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass) and not testy:
                out.append(finding("swallowed-exception", path, node.lineno, "The handler body is just `pass`."))
        elif isinstance(node, ast.Compare):
            for op, comp in zip(node.ops, node.comparators):
                if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comp, ast.Constant) and comp.value is None:
                    out.append(finding("compare-none", path, node.lineno))
        elif isinstance(node, ast.Call):
            name = _dotted(node.func)
            kwargs = {k.arg: k.value for k in node.keywords if k.arg}
            if name in ("eval", "exec") and not testy and node.args and not _is_const_str(node.args[0]):
                out.append(finding("eval-exec", path, node.lineno, f"`{name}` is called with a non-constant value."))
            if name == "os.system" and not testy:
                out.append(finding("os-system", path, node.lineno))
            if name.startswith("subprocess.") and isinstance(kwargs.get("shell"), ast.Constant) and kwargs["shell"].value is True:
                out.append(finding("shell-true", path, node.lineno, f"`{name}` is called with shell=True."))
            if name in ("pickle.loads", "pickle.load", "marshal.loads", "cPickle.loads") or (
                    name in ("yaml.load", "yaml.unsafe_load") and "Loader" not in kwargs):
                out.append(finding("unsafe-deserialize", path, node.lineno, f"`{name}` can run code embedded in the data."))
            if name in ("hashlib.md5", "hashlib.sha1"):
                out.append(finding("weak-hash", path, node.lineno, f"`{name}` is used."))
            if isinstance(kwargs.get("verify"), ast.Constant) and kwargs["verify"].value is False:
                out.append(finding("tls-verify-off", path, node.lineno, f"`{name or 'call'}` is called with verify=False."))
            if isinstance(kwargs.get("debug"), ast.Constant) and kwargs["debug"].value is True and name.endswith(("run", "Flask")):
                out.append(finding("debug-on", path, node.lineno, "The server is started with debug=True."))
            if isinstance(node.func, ast.Attribute) and node.func.attr in ("execute", "executemany", "raw", "executescript") and node.args:
                query = node.args[0]
                if _dynamic_string(query) and _SQL_WORDS.search(_sql_text(query)):
                    out.append(finding("sql-concat", path, node.lineno, "A SQL statement is assembled from variables."))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                tname = target.id if isinstance(target, ast.Name) else (target.attr if isinstance(target, ast.Attribute) else "")
                if not tname:
                    continue
                if _SECRET_NAME.search(tname) and _is_const_str(node.value) and not testy:
                    value = node.value.value
                    if len(value) >= 8 and not _PLACEHOLDER.search(value) and " " not in value.strip():
                        out.append(finding("hardcoded-secret", path, node.lineno, f"`{tname}` is assigned a literal value that looks like a secret (value not shown)."))
                if tname == "DEBUG" and isinstance(node.value, ast.Constant) and node.value.value is True and not testy:
                    out.append(finding("debug-on", path, node.lineno, "DEBUG is set to True."))
                if tname == "ALLOWED_HOSTS" and isinstance(node.value, (ast.List, ast.Tuple)) and any(
                        isinstance(e, ast.Constant) and e.value == "*" for e in node.value.elts):
                    out.append(finding("allowed-hosts-any", path, node.lineno))
    if public_total >= 8 and public_missing / public_total > 0.6 and not testy:
        out.append(finding("missing-docstrings", path, 0, f"{public_missing} of {public_total} public functions have no docstring."))
    return out


# ---------------------------------------------------------------- other languages (line patterns)
def review_lines(path: str, source: str, suffix: str) -> List[dict]:
    out: List[dict] = []
    testy = is_test_path(path)
    for number, line in enumerate(source.splitlines(), 1):
        if len(line) > 600:
            continue
        stripped = line.strip()
        if suffix in _JS and not testy:
            if re.search(r"\beval\s*\(", line) and not stripped.startswith("//"):
                out.append(finding("eval-exec", path, number, "`eval` is used."))
            if re.search(r"\.innerHTML\s*=|dangerouslySetInnerHTML|document\.write\(", line):
                out.append(finding("xss-sink", path, number))
            if re.search(r"rejectUnauthorized\s*:\s*false", line):
                out.append(finding("tls-verify-off", path, number))
            if re.search(r"(?<![=!<>])[!=]=(?!=)", line) and not re.search(r"[!=]=\s*null\b", line) and not stripped.startswith(("//", "*", "/*")):
                out.append(finding("js-loose-equality", path, number))
            if re.search(r"\bconsole\.log\(", line):
                out.append(finding("console-log", path, number))
            if re.search(r"child_process|\bexec(Sync)?\(\s*`", line) and "`" in line and "${" in line:
                out.append(finding("shell-true", path, number, "A shell command is built from a template string."))
            m = _JS_SECRET.search(line)
            if m and not _PLACEHOLDER.search(m.group(5)) and "process.env" not in line:
                out.append(finding("hardcoded-secret", path, number, f"`{m.group(1)}` is assigned a literal value (value not shown)."))
        if re.search(r"\b(TODO|FIXME|HACK|XXX)\b", line) and re.search(r"(#|//|/\*|\*|--|<!--)", line) and not testy:
            out.append(finding("todo-comment", path, number))
        if _SECRET_VALUE.search(line) and not testy:
            out.append(finding("hardcoded-secret", path, number, "A token with a well-known provider format is in the file (value not shown)."))
        if "-----BEGIN" in line and "PRIVATE KEY-----" in line:
            out.append(finding("private-key", path, number))
    return out


def review_python_text_patterns(path: str, source: str) -> List[dict]:
    """TODO comments and provider-format tokens in Python files (the AST skips comments)."""
    return [f for f in review_lines(path, source, ".py") if f["rule"] in ("todo-comment", "private-key") or
            (f["rule"] == "hardcoded-secret" and "provider format" in f["detail"])]


# ---------------------------------------------------------------- repository level
def review_structure(paths: List[str], manifests: Optional[list] = None) -> List[dict]:
    lower = {p.lower() for p in paths}
    names = {p.lower().rsplit("/", 1)[-1] for p in paths}
    out = []
    if not any(n.startswith("readme") for n in names):
        out.append(finding("missing-readme", "(repository)"))
    if not any(is_test_path(p) for p in paths):
        out.append(finding("missing-tests", "(repository)"))
    if ".gitignore" not in names:
        out.append(finding("missing-gitignore", "(repository)"))
    if not any(p.startswith(".github/workflows/") or p in (".gitlab-ci.yml", "jenkinsfile", ".travis.yml", "azure-pipelines.yml") or p.startswith(".circleci/") for p in lower):
        out.append(finding("missing-ci", "(repository)"))
    if "package.json" in names and not names & {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}:
        out.append(finding("missing-lockfile", "package.json", 0, "package.json exists but no lock file was found."))
    for p in paths:
        base = p.rsplit("/", 1)[-1]
        if base == ".env" or (base.startswith(".env.") and not base.endswith((".example", ".sample", ".template", ".dist"))):
            out.append(finding("env-file-committed", p))
        if base.endswith((".pem", ".key")) and "pub" not in base:
            out.append(finding("private-key", p, 0, "A key file is part of the repository (content not read)."))
    return out


# ---------------------------------------------------------------- driver
def read_text_safely(root: Path, rel: str, max_bytes: int = MAX_FILE_BYTES) -> Optional[str]:
    """Read one stored file as text. The path must stay inside the repository copy and must not be a symlink."""
    try:
        target = (root / rel)
        if target.is_symlink() or not target.is_file():
            return None
        resolved = target.resolve()
        if root.resolve() not in resolved.parents:
            return None
        with open(resolved, "rb") as fh:
            data = fh.read(max_bytes + 1)
    except (OSError, ValueError):
        return None
    if b"\x00" in data[:4096]:
        return None
    return data[:max_bytes].decode("utf-8", "ignore")


def review_repository(root: Path, files: List[dict], only: Optional[str] = None,
                      reader: Callable = read_text_safely) -> Dict:
    """files = [{path, size, language}] from repository_files. Returns {findings, summary, files_scanned, truncated}."""
    paths = [f["path"] for f in files]
    findings = review_structure(paths)
    scanned, truncated = 0, False
    for row in sorted(files, key=lambda f: f["path"]):
        path = row["path"]
        suffix = Path(path).suffix.lower()
        if suffix not in _PY and suffix not in _JS and suffix not in (".java", ".go", ".rb", ".php", ".cs", ".rs", ".kt", ".yml", ".yaml", ".json", ".toml", ".cfg", ".ini"):
            continue
        if row.get("size", 0) > MAX_FILE_BYTES or ".min." in path or "/node_modules/" in "/" + path or "/vendor/" in "/" + path:
            continue
        if scanned >= MAX_FILES:
            truncated = True
            break
        text = reader(root, path)
        if text is None:
            continue
        scanned += 1
        if suffix in _PY:
            findings += review_python(path, text) + review_python_text_patterns(path, text)
        elif suffix in _JS or suffix in (".java", ".go", ".rb", ".php", ".cs", ".rs", ".kt"):
            findings += review_lines(path, text, suffix)
        else:                                                    # config files: only provider-format tokens / private keys
            findings += [f for f in review_lines(path, text, suffix) if f["rule"] in ("private-key",) or
                         (f["rule"] == "hardcoded-secret" and "provider format" in f["detail"])]
    # de-duplicate, cap noisy rules, order by severity
    seen, per_rule, kept = set(), {}, []
    for f in sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]], f["rule"], f["path"], f["line"])):
        if f["id"] in seen:
            continue
        seen.add(f["id"])
        if per_rule.get(f["rule"], 0) >= MAX_PER_RULE:
            per_rule[f["rule"] + "#extra"] = per_rule.get(f["rule"] + "#extra", 0) + 1
            continue
        per_rule[f["rule"]] = per_rule.get(f["rule"], 0) + 1
        kept.append(f)
    hidden = sum(v for k, v in per_rule.items() if k.endswith("#extra"))
    kept = kept[:MAX_FINDINGS]
    if only:
        kept = [f for f in kept if f["category"] == only]
    summary = {c: sum(1 for f in kept if f["category"] == c) for c in CATEGORIES}
    summary["high"] = sum(1 for f in kept if f["severity"] == "high")
    return {"findings": kept, "summary": summary, "files_scanned": scanned, "truncated": truncated, "hidden_repeats": hidden}

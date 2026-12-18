"""Cut source files into searchable pieces ("chunks"): functions, classes, methods, module headers and snippets.

* Python is parsed with the standard `ast` module (parsing only - the code is never imported or run), so every function,
  class and method becomes one chunk with its exact line range, signature and docstring.
* JavaScript / TypeScript, Java, Kotlin, C#, Go, Rust, Ruby and PHP use a few line-based regular expressions that find
  declarations (good enough to label chunks; not a real parser).
* Everything else (shell, SQL, Vue ...) or a file that cannot be parsed falls back to overlapping line windows.

Each chunk also carries `text`: the string that is actually embedded. It starts with the most informative parts (kind,
name split into words, signature, docstring, file path) because embedding models only read the first few hundred tokens.
"""
import ast
import re
from dataclasses import dataclass, field
from typing import List, Optional

from .text import split_words

WINDOW_LINES = 40
WINDOW_OVERLAP = 8
MAX_PARTS_PER_FUNCTION = 5
EMBED_CODE_CHARS = 900
MAX_STORED_CHARS = 6000
MAX_LINE_LENGTH = 1000                       # a longer line means minified / generated code

KINDS = ("function", "method", "class", "module", "snippet")


@dataclass
class Chunk:
    path: str
    language: str
    kind: str                                # one of KINDS
    name: str                                # "" for plain snippets
    qualified_name: str                      # Class.method
    start_line: int                          # 1-based, inclusive
    end_line: int
    code: str                                # what the user sees (possibly truncated)
    signature: str = ""
    docstring: str = ""
    truncated: bool = False
    text: str = field(default="", repr=False)


# ---------------------------------------------------------------- which files are worth indexing
def looks_binary(sample: bytes) -> bool:
    return b"\x00" in sample


def looks_generated(source: str, path: str) -> bool:
    lower = path.lower()
    if lower.endswith((".min.js", ".min.css", ".map", ".lock")) or "package-lock" in lower or lower.endswith(".d.ts"):
        return True
    lines = source.splitlines()
    return bool(lines) and (max(len(l) for l in lines) > MAX_LINE_LENGTH)


# ---------------------------------------------------------------- embedding text
def _embedding_text(chunk: Chunk) -> str:
    name_words = " ".join(split_words(chunk.qualified_name or chunk.name))
    path_words = " ".join(split_words(chunk.path.replace("/", " ")))
    parts = [f"{chunk.kind} {chunk.qualified_name or chunk.name} {name_words}".strip()]
    if chunk.signature:
        parts.append(chunk.signature)
    if chunk.docstring:
        parts.append(chunk.docstring[:300])
    parts.append(f"file {chunk.path} {path_words}")
    parts.append(chunk.code[:EMBED_CODE_CHARS])
    return "\n".join(parts)


def _finish(chunk: Chunk) -> Chunk:
    if len(chunk.code) > MAX_STORED_CHARS:
        chunk.code = chunk.code[:MAX_STORED_CHARS]
        chunk.truncated = True
    chunk.text = _embedding_text(chunk)
    return chunk


def _clip(lines: List[str], start: int, end: int, max_lines: int):
    """lines[start-1:end] (1-based, inclusive), cut to max_lines. Returns (code, real_end_line, truncated)."""
    stop = min(end, start + max_lines - 1)
    return "\n".join(lines[start - 1:stop]), stop, stop < end


# ---------------------------------------------------------------- Python (ast)
def _signature(lines: List[str], node) -> str:
    out = []
    for i in range(node.lineno - 1, min(node.lineno + 4, len(lines))):
        out.append(lines[i].strip())
        if lines[i].rstrip().endswith(":"):
            break
    return " ".join(out)[:300]


def _py_node_chunk(lines, node, path, qualified, kind, max_lines, end=None) -> Chunk:
    start = min([d.lineno for d in node.decorator_list] + [node.lineno])
    code, stop, truncated = _clip(lines, start, end or node.end_lineno, max_lines)
    return Chunk(path=path, language="Python", kind=kind, name=node.name, qualified_name=qualified, start_line=start,
                 end_line=stop, code=code, signature=_signature(lines, node), docstring=ast.get_docstring(node) or "",
                 truncated=truncated)


def _py_long_parts(lines, node, path, qualified, kind, max_lines) -> List[Chunk]:
    """A function longer than max_lines: the first part is the function chunk, the rest become snippet chunks."""
    start = min([d.lineno for d in node.decorator_list] + [node.lineno])
    parts, cursor, n = [], start + max_lines, 2
    while cursor <= node.end_lineno and n <= MAX_PARTS_PER_FUNCTION + 1:
        code, stop, _ = _clip(lines, cursor, node.end_lineno, max_lines)
        if code.strip():
            parts.append(Chunk(path=path, language="Python", kind="snippet", name=f"{qualified} (part {n})",
                               qualified_name=f"{qualified} (part {n})", start_line=cursor, end_line=stop, code=code,
                               signature=_signature(lines, node)))
        cursor, n = stop + 1, n + 1
    return parts


def _py_walk(body, lines, path, prefix, max_lines, out: List[Chunk], in_class: bool) -> None:
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualified = f"{prefix}{node.name}"
            kind = "method" if in_class else "function"
            out.append(_py_node_chunk(lines, node, path, qualified, kind, max_lines))
            if node.end_lineno - node.lineno + 1 > max_lines:
                out.extend(_py_long_parts(lines, node, path, qualified, kind, max_lines))
        elif isinstance(node, ast.ClassDef):
            qualified = f"{prefix}{node.name}"
            first_def = next((n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))), None)
            head_end = (min([d.lineno for d in first_def.decorator_list] + [first_def.lineno]) - 1) if first_def else node.end_lineno
            out.append(_py_node_chunk(lines, node, path, qualified, "class", max_lines, end=max(head_end, node.lineno)))
            _py_walk(node.body, lines, path, qualified + ".", max_lines, out, in_class=True)


def _py_module_chunk(tree: ast.Module, lines, path, max_lines) -> Optional[Chunk]:
    """Module docstring plus the top-level statements that are not imports, functions or classes (scripts, routes ...)."""
    keep = [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom))]
    if not keep:
        return None
    first, last = keep[0].lineno, keep[-1].end_lineno
    picked, total = [], 0
    for node in keep:
        seg = "\n".join(lines[node.lineno - 1:node.end_lineno])
        picked.append(seg)
        total += seg.count("\n") + 1
        if total >= max_lines:
            break
    code = "\n".join(picked)
    code_lines = code.splitlines()[:max_lines]
    return Chunk(path=path, language="Python", kind="module", name=path.rsplit("/", 1)[-1], qualified_name=path.rsplit("/", 1)[-1],
                 start_line=first, end_line=min(last, first + max_lines - 1), code="\n".join(code_lines),
                 docstring=ast.get_docstring(tree) or "", truncated=len(code.splitlines()) > max_lines)


def _chunk_python(path: str, source: str, max_lines: int) -> Optional[List[Chunk]]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None                                                      # caller falls back to windows
    lines = source.splitlines()
    out: List[Chunk] = []
    module = _py_module_chunk(tree, lines, path, max_lines)
    if module:
        out.append(module)
    _py_walk(tree.body, lines, path, "", max_lines, out, in_class=False)
    return out


# ---------------------------------------------------------------- other languages (declaration regexes)
_KW = r"(?:if|for|while|switch|catch|return|else|do|try|new|throw|typeof|await|super|this)"
_JS = [
    ("function", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+(?P<name>[A-Za-z_$][\w$]*)")),
    ("class", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(?P<name>[A-Za-z_$][\w$]*)")),
    ("function", re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>")),
    ("method", re.compile(r"^\s{2,}(?:public\s+|private\s+|protected\s+|static\s+|async\s+)*(?!" + _KW + r"\b)(?P<name>[A-Za-z_$][\w$]*)\s*\([^)]*\)\s*(?::\s*[^{]+)?\{\s*$")),
]
_JAVA = [
    ("class", re.compile(r"^\s*(?:(?:public|protected|private|abstract|final|static|sealed|data)\s+)*(?:class|interface|enum|record|object)\s+(?P<name>\w+)")),
    ("method", re.compile(r"^\s*(?:(?:public|protected|private|static|final|abstract|synchronized|override|async)\s+)+[\w<>\[\],.?\s]+?\s+(?P<name>\w+)\s*\([^;{)]*\)?[^;{]*\{\s*$")),
    ("function", re.compile(r"^\s*(?:(?:public|private|internal|override|suspend)\s+)*fun\s+(?:<[^>]+>\s*)?(?:\w+\.)?(?P<name>\w+)\s*\(")),
]
_GO = [
    ("function", re.compile(r"^func\s+(?:\([^)]*\)\s*)?(?P<name>\w+)\s*[\[(]")),
    ("class", re.compile(r"^type\s+(?P<name>\w+)\s+(?:struct|interface)\b")),
]
_RUST = [
    ("function", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(?P<name>\w+)")),
    ("class", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|impl)\s+(?:<[^>]*>\s*)?(?P<name>\w+)")),
]
_RUBY = [
    ("function", re.compile(r"^\s*def\s+(?:self\.)?(?P<name>\w+[?!=]?)")),
    ("class", re.compile(r"^\s*(?:class|module)\s+(?P<name>[A-Z]\w*)")),
]
_PHP = [
    ("function", re.compile(r"^\s*(?:(?:public|protected|private|static|abstract|final)\s+)*function\s+&?(?P<name>\w+)\s*\(")),
    ("class", re.compile(r"^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait)\s+(?P<name>\w+)")),
]
DECLARATIONS = {
    "JavaScript": _JS, "TypeScript": _JS, "Java": _JAVA, "Kotlin": _JAVA, "C#": _JAVA, "Scala": _JAVA,
    "Go": _GO, "Rust": _RUST, "Ruby": _RUBY, "PHP": _PHP,
}
MAX_DECL_INDENT = 8


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t")) + 3 * line[:len(line) - len(line.lstrip(" \t"))].count("\t")


def _chunk_declarations(path: str, language: str, lines: List[str], max_lines: int) -> List[Chunk]:
    rules = DECLARATIONS[language]
    found = []                                                   # (line_no, indent, kind, name)
    for i, line in enumerate(lines, start=1):
        if len(line) > 400 or not line.strip() or line.lstrip().startswith(("//", "#", "*", "/*")):
            continue
        for kind, pattern in rules:
            m = pattern.match(line)
            if m:
                if _indent(line) <= MAX_DECL_INDENT:
                    found.append((i, _indent(line), kind, m.group("name")))
                break
    out: List[Chunk] = []
    owner: List[tuple] = []                                      # stack of (indent, class name) for qualified names
    for n, (line_no, indent, kind, name) in enumerate(found):
        end = len(lines)
        for later_no, later_indent, *_ in found[n + 1:]:
            if later_indent <= indent:
                end = later_no - 1
                break
        while owner and owner[-1][0] >= indent:
            owner.pop()
        qualified = ".".join([o[1] for o in owner] + [name])
        if kind == "class":
            owner.append((indent, name))
            nxt = found[n + 1][0] - 1 if n + 1 < len(found) else end
            end = min(end, max(nxt, line_no))                    # class chunk = header up to its first member
        code, stop, truncated = _clip(lines, line_no, max(end, line_no), max_lines)
        out.append(Chunk(path=path, language=language, kind=kind, name=name, qualified_name=qualified, start_line=line_no,
                         end_line=stop, code=code, signature=lines[line_no - 1].strip()[:300], truncated=truncated))
    return out


# ---------------------------------------------------------------- fallback: overlapping windows
def _chunk_windows(path: str, language: str, lines: List[str]) -> List[Chunk]:
    out, step = [], WINDOW_LINES - WINDOW_OVERLAP
    for start in range(0, len(lines), step):
        window = lines[start:start + WINDOW_LINES]
        if not "".join(window).strip():
            continue
        out.append(Chunk(path=path, language=language, kind="snippet", name="", qualified_name="", start_line=start + 1,
                         end_line=start + len(window), code="\n".join(window)))
        if start + WINDOW_LINES >= len(lines):
            break
    return out


# ---------------------------------------------------------------- public entry point
def chunk_source(path: str, language: str, source: str, max_lines: int = 80) -> List[Chunk]:
    """All chunks of one file. Never raises for odd input: unparsable files simply become line windows."""
    if not source.strip():
        return []
    lines = source.splitlines()
    chunks: Optional[List[Chunk]] = None
    if language == "Python":
        chunks = _chunk_python(path, source, max_lines)
    elif language in DECLARATIONS:
        chunks = _chunk_declarations(path, language, lines, max_lines) or None
    if not chunks:
        chunks = _chunk_windows(path, language, lines)
    return [_finish(c) for c in chunks]

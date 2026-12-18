"""Sprint 3: semantic code search + semantic issue recommendations.

HOW THESE TESTS WORK WITHOUT DOWNLOADING A MODEL
Real Sentence-Transformers models cannot be fetched inside the test run, so `ConceptEmbedder` below is a small deterministic
stand-in that maps words of the same *topic* (login, password, jwt, credential ...) onto the same dimension. That is enough
to prove everything RepoLens itself is responsible for - chunking, indexing, filters, ownership, deletion, failure
handling, ranking blend - and the headline example from the sprint: the query "Where is authentication handled?" finds
`check_credentials` and `issue_jwt` although neither name contains the query words. What it can NOT prove is the quality
of the real model; try it with `pip install sentence-transformers` (see README, Sprint 3).
"""
import json
import sys
import types
import zlib

import numpy as np
import pytest

from app import database
from app.config import settings
from app.recommender import (RULE_WEIGHT_SEM, SEMANTIC_WEIGHT, TFIDF_WEIGHT_SEM, Recommender, SemanticSimilarity,
                             profile_sentence)
from app.repositories.routes import get_service
from app.semantic import chunker, embeddings, vector_index
from app.semantic.embeddings import (EmbeddingUnavailable, HashingEmbedder, SentenceTransformerEmbedder, get_embedder)
from app.semantic.service import INDEX_CACHE, SemanticService, path_filter
from app.semantic.text import split_words, stem, tokens
from app.main import get_github
from conftest import FakeGitHub, make_issue, register
from test_repositories import make_zip, second_user, upload


# ================================================================ a deterministic "model"
CONCEPTS = [
    {"auth", "login", "logout", "password", "token", "jwt", "session", "credential", "sign", "authenticate",
     "authentication", "verify", "bcrypt", "hash", "oauth"},
    {"database", "mongo", "collection", "sql", "insert", "query"},
    {"render", "chart", "plot", "draw", "canvas"},
    {"email", "mail", "smtp", "send", "notify"},
]


class ConceptEmbedder(embeddings.Embedder):
    name, model, is_semantic = "concept-test", "concept-1", True
    NOISE = 32

    def __init__(self):
        self.stems = [{stem(w) for w in c} for c in CONCEPTS]
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        out = np.zeros((len(texts), len(CONCEPTS) + self.NOISE), dtype=np.float32)
        for row, text in enumerate(texts):
            for tok in tokens(text):
                for i, group in enumerate(self.stems):
                    if tok in group:
                        out[row, i] += 1.0
                out[row, len(CONCEPTS) + zlib.crc32(tok.encode()) % self.NOISE] += 0.15
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (out / norms).astype(np.float32)


@pytest.fixture
def concept(monkeypatch):
    """Install the ConceptEmbedder as THE embedder of the application."""
    emb = ConceptEmbedder()
    monkeypatch.setattr(embeddings, "get_embedder", lambda: emb)
    INDEX_CACHE._items.clear()
    SemanticSimilarity._cache.clear()                  # the issue-embedding cache must not leak between tests
    return emb


SECURITY_PY = '''"""Security helpers."""
import hashlib


def check_credentials(username, pw):
    """Compare the supplied secret with the stored value."""
    return hashlib.sha256(pw.encode()).hexdigest() == STORED.get(username)


def issue_jwt(user):
    """Create a signed token for the user."""
    return sign({"sub": user})


class SessionStore:
    """Keeps logged-in sessions."""

    def create(self, user):
        return "session-id"

    def destroy(self, sid):
        pass
'''
CHARTS_PY = '''def render_chart(data):
    """Draw a bar chart."""
    return plot(data)
'''
MAIL_PY = '''def send_email(to, body):
    """Deliver a message through SMTP."""
    return smtp.send(to, body)
'''
DB_PY = '''def connect_database(uri):
    """Open a MongoDB connection."""
    return Mongo(uri)
'''
LOGIN_JS = '''export function signIn(user, password) {
  return fetch("/api/login", { method: "POST" });
}
'''
FILES = {"app/security.py": SECURITY_PY, "app/charts.py": CHARTS_PY, "app/mail.py": MAIL_PY, "app/db.py": DB_PY,
         "web/login.js": LOGIN_JS, "README.md": "# Demo\n"}


def add_repo(client, files=None, name="Demo"):
    r = upload(client, data=make_zip(files or FILES), name=name)
    assert r.status_code == 202, r.text
    return r.json()["repository"]["id"]


def repo_info(client, repo_id):
    return client.get(f"/api/repositories/{repo_id}").json()["repository"]


def search(client, q, **params):
    return client.get("/api/search/code", params={"q": q, **params})


def names(response):
    return [h["qualified_name"] for h in response.json()["results"]]


# ================================================================ text helpers
def test_split_words_and_stem():
    assert split_words("getCurrentUser_v2") == ["get", "current", "user", "v", "2"]
    assert split_words("HTTPServer") == ["http", "server"]
    assert stem("authentication") == stem("authenticate") == stem("authenticated") == stem("authenticator")
    assert tokens("Where is authentication handled?") == ["authenticat"]


# ================================================================ chunker
def kinds(chunks):
    return [(c.kind, c.qualified_name) for c in chunks]


def test_python_chunks_functions_classes_methods():
    chunks = chunker.chunk_source("app/security.py", "Python", SECURITY_PY)
    assert kinds(chunks) == [("module", "security.py"), ("function", "check_credentials"), ("function", "issue_jwt"),
                             ("class", "SessionStore"), ("method", "SessionStore.create"), ("method", "SessionStore.destroy")]
    fn = next(c for c in chunks if c.name == "check_credentials")
    assert (fn.start_line, fn.end_line) == (5, 7)
    assert fn.signature == "def check_credentials(username, pw):" and fn.docstring.startswith("Compare the supplied")
    assert fn.code.splitlines()[0] == "def check_credentials(username, pw):"
    cls = next(c for c in chunks if c.kind == "class")
    assert "Keeps logged-in sessions" in cls.code and "def create" not in cls.code         # class chunk = header only


def test_python_decorators_async_and_nested_class():
    src = "@app.get('/x')\nasync def handler():\n    pass\n\nclass A:\n    class B:\n        def m(self):\n            pass\n"
    chunks = chunker.chunk_source("x.py", "Python", src)
    handler = next(c for c in chunks if c.name == "handler")
    assert handler.start_line == 1 and handler.code.startswith("@app.get")                 # decorator belongs to the chunk
    assert "A.B.m" in [c.qualified_name for c in chunks] and ("method", "A.B.m") in kinds(chunks)


def test_unparsable_python_falls_back_to_windows():
    chunks = chunker.chunk_source("broken.py", "Python", "def (:\n" + "x = 1\n" * 100)
    assert chunks and all(c.kind == "snippet" for c in chunks)
    assert chunks[0].start_line == 1 and chunks[1].start_line == chunker.WINDOW_LINES - chunker.WINDOW_OVERLAP + 1


def test_long_function_is_cut_into_parts():
    body = "".join(f"    x{i} = {i}\n" for i in range(250))
    chunks = chunker.chunk_source("big.py", "Python", "def big():\n" + body, max_lines=80)
    first = chunks[0]
    assert first.kind == "function" and first.truncated and first.end_line == 80
    parts = [c for c in chunks if c.kind == "snippet"]
    assert [p.name for p in parts][:2] == ["big (part 2)", "big (part 3)"] and parts[0].start_line == 81


def test_javascript_declarations():
    src = ("import x from 'y';\nexport async function login(req) {\n  return 1;\n}\nconst verify = async (t) => {\n  return t;\n};\n"
           "export default class Auth {\n  constructor(a) {\n    this.a = a;\n  }\n  check(user) {\n    if (user) {\n      return 1;\n    }\n  }\n}\n")
    got = kinds(chunker.chunk_source("auth.js", "JavaScript", src))
    assert got == [("function", "login"), ("function", "verify"), ("class", "Auth"), ("method", "Auth.constructor"), ("method", "Auth.check")]


def test_go_java_ruby_declarations():
    go = "package a\n\nfunc (s *Server) Login(u string) bool {\n\treturn true\n}\n\ntype Server struct {\n}\n"
    assert kinds(chunker.chunk_source("a.go", "Go", go)) == [("function", "Login"), ("class", "Server")]
    java = "public class Auth {\n    public boolean login(String u) {\n        return true;\n    }\n}\n"
    assert kinds(chunker.chunk_source("Auth.java", "Java", java)) == [("class", "Auth"), ("method", "Auth.login")]
    ruby = "class Auth\n  def login(u)\n    true\n  end\nend\n"
    assert kinds(chunker.chunk_source("a.rb", "Ruby", ruby)) == [("class", "Auth"), ("function", "Auth.login")]


def test_other_languages_become_windows_and_empty_files_nothing():
    chunks = chunker.chunk_source("run.sh", "Shell", "echo hi\n" * 5)
    assert len(chunks) == 1 and chunks[0].kind == "snippet" and (chunks[0].start_line, chunks[0].end_line) == (1, 5)
    assert chunker.chunk_source("e.py", "Python", "  \n\n") == []


def test_generated_and_binary_detection():
    assert chunker.looks_generated("a" * 2000, "dist/app.js") and chunker.looks_generated("x", "lib.min.js")
    assert chunker.looks_generated("x", "package-lock.json") and not chunker.looks_generated("x = 1\n", "a.py")
    assert chunker.looks_binary(b"ab\x00cd") and not chunker.looks_binary(b"abcd")


def test_embedding_text_leads_with_split_name_and_docs():
    chunk = chunker.chunk_source("app/security.py", "Python", SECURITY_PY)[1]
    head = chunk.text.splitlines()
    assert head[0] == "function check_credentials check credentials" and "Compare the supplied secret" in chunk.text
    assert "app security py" in chunk.text


# ================================================================ embedders
def test_hashing_embedder_is_deterministic_unit_length_and_fuzzy():
    emb = HashingEmbedder()
    a, b = emb.encode(["def authenticate_user(name)"]), emb.encode(["def authenticate_user(name)"])
    assert np.array_equal(a, b) and abs(float(np.linalg.norm(a[0])) - 1.0) < 1e-5 and a.dtype == np.float32
    q, close, far = emb.encode(["Where is authentication handled?", "def authenticate_user(pw)", "def render_chart(d)"])
    assert float(q @ close) > float(q @ far) and emb.encode([""]).shape == (1, 512)
    assert not emb.is_semantic


def test_sentence_transformer_wrapper_contract(monkeypatch):
    calls = {}

    class FakeModel:
        def __init__(self, name):
            calls["name"] = name

        def encode(self, texts, **kw):
            calls["kw"] = kw
            return np.ones((len(texts), 4), dtype=np.float64) / 2

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=FakeModel))
    emb = SentenceTransformerEmbedder("some/model", batch_size=7)
    out = emb.encode(["a", "b"])
    assert out.shape == (2, 4) and out.dtype == np.float32 and calls["name"] == "some/model"
    assert calls["kw"]["normalize_embeddings"] is True and calls["kw"]["batch_size"] == 7 and emb.is_semantic


def test_sentence_transformer_load_failure_is_a_clear_error(monkeypatch):
    def boom(name):
        raise OSError("no internet")
    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=boom))
    with pytest.raises(EmbeddingUnavailable) as exc:
        SentenceTransformerEmbedder("some/model").encode(["x"])
    assert "no internet" in str(exc.value) and "EMBEDDING_BACKEND=hashing" in str(exc.value)


def test_get_embedder_selection(monkeypatch):
    assert get_embedder().name == "hashing" and get_embedder() is get_embedder()
    monkeypatch.setattr(settings, "EMBEDDING_BACKEND", "nonsense")
    with pytest.raises(EmbeddingUnavailable):
        get_embedder()
    monkeypatch.setattr(embeddings, "sentence_transformers_installed", lambda: False)
    monkeypatch.setattr(settings, "EMBEDDING_BACKEND", "sentence-transformers")
    with pytest.raises(EmbeddingUnavailable) as exc:
        get_embedder()
    assert "pip install sentence-transformers" in str(exc.value)
    monkeypatch.setattr(settings, "EMBEDDING_BACKEND", "auto")
    assert get_embedder().name == "hashing"                                   # auto falls back when the package is missing
    monkeypatch.setattr(embeddings, "sentence_transformers_installed", lambda: True)
    assert get_embedder().name == "sentence-transformers" and get_embedder().is_semantic


# ================================================================ vector index (FAISS and the numpy fallback)
def unit(n, dim=8, seed=0):
    x = np.random.default_rng(seed).normal(size=(n, dim)).astype(np.float32)
    return x / np.linalg.norm(x, axis=1, keepdims=True)


@pytest.fixture(params=["faiss", "numpy"])
def make_index(request, monkeypatch):
    monkeypatch.setattr(settings, "VECTOR_BACKEND", request.param)
    return lambda dim: vector_index.new_index(dim)


def test_index_search_filter_and_roundtrip(make_index, tmp_path):
    x = unit(40)
    index = make_index(8)
    index.add(x)
    scores, ids = index.search(x[7], 3)
    assert ids[0] == 7 and abs(scores[0] - 1.0) < 1e-5 and list(scores) == sorted(scores, reverse=True)
    _, ids = index.search(x[7], 3, np.array([2, 3, 4], dtype=np.int64))            # only allowed ids may appear
    assert set(ids) <= {2, 3, 4} and len(ids) == 3
    assert len(index.search(x[7], 3, np.array([], dtype=np.int64))[1]) == 0
    assert len(index.search(x[7], 500)[1]) == 40                                   # k larger than the index is fine
    index.save(tmp_path)
    loaded = vector_index.load_index(tmp_path, index.format, 8)
    assert loaded.ntotal == 40 and loaded.search(x[7], 1)[1][0] == 7


def test_index_backend_selection_and_missing_faiss(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "VECTOR_BACKEND", "numpy")
    assert vector_index.new_index(4).format == "numpy"
    monkeypatch.setattr(settings, "VECTOR_BACKEND", "faiss")
    monkeypatch.setattr(vector_index, "faiss_installed", lambda: False)
    with pytest.raises(vector_index.IndexUnavailable):
        vector_index.new_index(4)
    with pytest.raises(vector_index.IndexUnavailable):
        vector_index.load_index(tmp_path, "faiss", 4)                              # built with FAISS, FAISS now missing
    monkeypatch.setattr(settings, "VECTOR_BACKEND", "auto")
    assert vector_index.new_index(4).format == "numpy"                             # auto falls back


# ================================================================ file filter
def test_path_filter_is_escaped_and_limited():
    assert path_filter("") is None
    plain = path_filter("auth.py")
    assert plain["$regex"] == r"auth\.py" and plain["$options"] == "i"
    assert path_filter("*.js")["$regex"] == r"(^|/).*\.js$"
    assert path_filter("src/*.py")["$regex"] == r"^src/.*\.py$"
    assert path_filter("(a+)+$")["$regex"] == r"\(a\+\)\+\$"                       # user text can never act as a regex
    from app.semantic.service import SemanticError
    with pytest.raises(SemanticError):
        path_filter("*a*b*c*d")


# ================================================================ indexing on import + the sprint's example
def test_upload_builds_the_index_automatically(client, logged_in, concept):
    repo_id = add_repo(client)
    sem = repo_info(client, repo_id)["semantic"]
    assert sem["status"] == "ready" and sem["backend"] == "concept-test" and sem["model"] == "concept-1"
    assert sem["chunks"] >= 10 and sem["files"] == 5 and sem["indexed_version"] == 1 and not sem["capped"]
    assert "generation" not in sem and "path" not in json.dumps(sem)            # nothing internal leaks to the browser


def test_where_is_authentication_handled(client, logged_in, concept):
    add_repo(client)
    r = search(client, "Where is authentication handled?")
    assert r.status_code == 200
    data = r.json()
    top = names(r)
    # Authentication code is found although NO name contains the words of the query ...
    assert all("authentication" not in h["name"].lower() and "handled" not in h["name"].lower() for h in data["results"])
    assert {"check_credentials", "issue_jwt"} <= set(top[:6])
    assert "SessionStore.create" in top and "signIn" in top                        # ... in Python AND JavaScript
    # ... and unrelated code is not returned at all
    assert not {"render_chart", "send_email", "connect_database"} & set(top)
    assert data["backend"] == {"name": "concept-test", "model": "concept-1", "semantic": True}
    assert data["searched"]["repositories"] == 1 and data["not_searched"] == [] and data["took_ms"] >= 0


def test_result_shape_ordering_and_line_numbers(client, logged_in, concept):
    repo_id = add_repo(client, name="Demo")
    hits = search(client, "verify password credentials").json()["results"]
    assert [h["score"] for h in hits] == sorted((h["score"] for h in hits), reverse=True)
    hit = next(h for h in hits if h["qualified_name"] == "check_credentials")
    assert hit["repo_id"] == repo_id and hit["repo_name"] == "Demo" and hit["path"] == "app/security.py"
    assert (hit["language"], hit["kind"], hit["start_line"], hit["end_line"]) == ("Python", "function", 5, 7)
    assert hit["snippet"].startswith("def check_credentials") and hit["signature"].endswith(":")
    assert 0 < hit["semantic_score"] <= 1 and hit["score"] >= hit["semantic_score"] and hit["truncated"] is False
    assert set(hit) >= {"keyword_overlap", "semantic_score", "score", "repo_id", "repo_name", "snippet"}


def test_exact_words_still_work(client, logged_in, concept):
    """Keyword hits are not lost: a query that names the function finds it first, and gets the keyword bonus."""
    add_repo(client)
    r = search(client, "render_chart")
    assert names(r)[0] == "render_chart" and r.json()["results"][0]["keyword_overlap"] > 0


# ================================================================ filters (language / file / repository / kind)
def test_filters_language_file_kind(client, logged_in, concept):
    add_repo(client)
    q = "authentication"
    assert {h["language"] for h in search(client, q, language="JavaScript").json()["results"]} == {"JavaScript"}
    assert {h["path"] for h in search(client, q, file="security").json()["results"]} == {"app/security.py"}
    assert {h["path"] for h in search(client, q, file="*.js").json()["results"]} == {"web/login.js"}
    assert {h["path"] for h in search(client, q, file="APP/SECURITY.PY").json()["results"]} == {"app/security.py"}
    assert {h["kind"] for h in search(client, q, kind="method").json()["results"]} == {"method"}
    both = search(client, q, language="Python", kind="function").json()["results"]
    assert both and all(h["language"] == "Python" and h["kind"] == "function" for h in both)
    empty = search(client, q, language="Rust")
    assert empty.status_code == 200 and empty.json()["results"] == []


def test_filter_by_repository_and_search_across_repositories(client, logged_in, concept):
    a = add_repo(client, {"auth.py": SECURITY_PY}, name="Alpha")
    b = add_repo(client, {"login.py": "def login_user(name, password):\n    '''Sign the user in.'''\n    return True\n"}, name="Beta")
    both = search(client, "authentication").json()
    assert {h["repo_name"] for h in both["results"]} == {"Alpha", "Beta"} and both["searched"]["repositories"] == 2
    only_b = search(client, "authentication", repo=[b]).json()
    assert {h["repo_id"] for h in only_b["results"]} == {b} and only_b["searched"]["repositories"] == 1
    two = client.get("/api/search/code", params=[("q", "authentication"), ("repo", a), ("repo", b)]).json()
    assert {h["repo_id"] for h in two["results"]} == {a, b}


def test_limit_and_validation(client, logged_in, concept):
    add_repo(client)
    assert len(search(client, "authentication", limit=2).json()["results"]) == 2
    for params in ({"q": ""}, {"q": "   "}, {"q": "x" * 301}, {"q": "a", "limit": 0}, {"q": "a", "limit": 51},
                   {"q": "a", "kind": "banana"}, {"q": "a", "file": "*a*b*c*d"}):
        assert search(client, **{"q": params.pop("q"), **params}).status_code == 422, params
    assert client.get("/api/search/code").status_code == 422                       # q is required


def test_search_needs_login(client):
    assert client.get("/api/search/code", params={"q": "x"}).status_code == 401
    assert client.get("/api/search/info").status_code == 401


def test_search_info(client, logged_in, concept):
    info = client.get("/api/search/info").json()
    assert info["available"] and info["semantic"] and info["backend"] == "concept-test" and "method" in info["kinds"]


# ================================================================ ownership / isolation
def test_users_cannot_search_each_others_repositories(client, logged_in, concept):
    repo_id = add_repo(client, name="Mine")
    other = second_user()
    # naming a stranger's repository looks exactly like a missing one
    assert other.get("/api/search/code", params={"q": "authentication", "repo": repo_id}).status_code == 404
    assert other.get("/api/search/code", params={"q": "authentication", "repo": "not-an-id"}).status_code == 404
    # a search without a repository only ever covers the caller's own repositories (here: none)
    r = other.get("/api/search/code", params={"q": "authentication"}).json()
    assert r["results"] == [] and r["searched"]["repositories"] == 0
    assert other.post(f"/api/repositories/{repo_id}/reindex").status_code == 404
    assert search(client, "authentication").json()["results"]                      # the owner still finds her code
    other.__exit__(None, None, None)


# ================================================================ not indexed / re-index / failures
def test_repository_without_index_is_reported_and_can_be_indexed(client, logged_in, concept, monkeypatch):
    monkeypatch.setattr(settings, "SEMANTIC_INDEXING", False)
    repo_id = add_repo(client)
    assert repo_info(client, repo_id)["semantic"]["status"] == "none"
    r = search(client, "authentication").json()
    assert r["results"] == [] and r["not_searched"] == [{"id": repo_id, "name": "Demo", "reason": "not indexed yet"}]
    reindex = client.post(f"/api/repositories/{repo_id}/reindex")
    assert reindex.status_code == 202 and reindex.json()["repository"]["semantic"]["status"] == "indexing"
    assert repo_info(client, repo_id)["semantic"]["status"] == "ready"
    assert "check_credentials" in names(search(client, "authentication"))


def test_reindex_is_refused_while_busy(client, logged_in, concept):
    repo_id = add_repo(client)
    db = database.get_db()
    from bson import ObjectId
    from app.store import utcnow
    from datetime import timedelta
    db.repositories.update_one({"_id": ObjectId(repo_id)}, {"$set": {"semantic.status": "indexing", "semantic.at": utcnow()}})
    assert client.post(f"/api/repositories/{repo_id}/reindex").status_code == 409
    db.repositories.update_one({"_id": ObjectId(repo_id)}, {"$set": {"semantic.at": utcnow() - timedelta(hours=1)}})
    assert client.post(f"/api/repositories/{repo_id}/reindex").status_code == 202       # a crashed job counts as idle
    db.repositories.update_one({"_id": ObjectId(repo_id)}, {"$set": {"status": "processing"}})
    assert client.post(f"/api/repositories/{repo_id}/reindex").status_code == 409


def test_embedding_failure_keeps_the_repository_usable(client, logged_in, monkeypatch, concept):
    class Broken(ConceptEmbedder):
        def encode(self, texts):
            raise EmbeddingUnavailable("model could not be loaded")
    monkeypatch.setattr(embeddings, "get_embedder", lambda: Broken())
    repo_id = add_repo(client)
    repo = repo_info(client, repo_id)
    assert repo["status"] == "ready" and repo["semantic"]["status"] == "failed" and "could not be loaded" in repo["semantic"]["message"]
    assert client.get(f"/api/repositories/{repo_id}/files").json()["total"] == 6            # everything else still works
    r = search(client, "authentication").json()
    assert r["results"] == [] and r["not_searched"][0]["reason"].startswith("model could not")
    monkeypatch.setattr(embeddings, "get_embedder", lambda: concept)                           # fixed -> re-index works
    assert client.post(f"/api/repositories/{repo_id}/reindex").status_code == 202
    assert repo_info(client, repo_id)["semantic"]["status"] == "ready"


def test_query_time_embedding_failure_is_a_clean_503(client, logged_in, monkeypatch, concept):
    add_repo(client)
    original = concept.encode

    def flaky(texts):
        raise EmbeddingUnavailable("model could not be loaded")
    monkeypatch.setattr(concept, "encode", flaky)
    r = search(client, "authentication")
    assert r.status_code == 503 and "model could not be loaded" in r.json()["detail"]
    monkeypatch.setattr(concept, "encode", original)


def test_changing_the_embedding_model_marks_indexes_as_outdated(client, logged_in, monkeypatch, concept):
    repo_id = add_repo(client)
    newer = ConceptEmbedder()
    newer.model = "concept-2"
    monkeypatch.setattr(embeddings, "get_embedder", lambda: newer)
    r = search(client, "authentication").json()
    assert r["results"] == [] and "different embedding model" in r["not_searched"][0]["reason"]
    assert client.post(f"/api/repositories/{repo_id}/reindex").status_code == 202
    assert repo_info(client, repo_id)["semantic"]["model"] == "concept-2" and search(client, "authentication").json()["results"]


def test_restart_recovery_marks_interrupted_indexing_as_failed(client, logged_in, concept):
    from bson import ObjectId
    repo_id = add_repo(client)
    database.get_db().repositories.update_one({"_id": ObjectId(repo_id)}, {"$set": {"semantic.status": "indexing"}})
    assert get_service().recover_interrupted() == 1
    sem = repo_info(client, repo_id)["semantic"]
    assert sem["status"] == "failed" and "restarted" in sem["message"]


# ================================================================ index content rules
def test_skips_generated_binary_prose_and_oversized_files(client, logged_in, concept, monkeypatch):
    monkeypatch.setattr(settings, "MAX_INDEXED_FILE_BYTES", 2000)
    files = {"ok.py": "def ok():\n    return 1\n", "bundle.js": "var a=" + "1," * 600 + "0;\n", "notes.md": "# login password\n",
             "data.bin.py": "def x():\n    pass\n\x00\x00", "huge.py": "x = 1\n" * 1000}
    repo_id = add_repo(client, files)
    sem = repo_info(client, repo_id)["semantic"]
    assert sem["files"] == 1 and {s["reason"] for s in sem["skipped"]} == {"too large", "binary", "minified or generated"} \
        or {s["reason"] for s in sem["skipped"]} >= {"too large", "binary"}
    assert {h["path"] for h in search(client, "login password", language="Markdown").json()["results"]} == set()


def test_chunk_cap(client, logged_in, concept, monkeypatch):
    monkeypatch.setattr(settings, "MAX_CHUNKS_PER_REPO", 3)
    repo_id = add_repo(client)
    sem = repo_info(client, repo_id)["semantic"]
    assert sem["chunks"] == 3 and sem["capped"] is True


def test_uploaded_code_is_parsed_never_executed(client, logged_in, concept, tmp_path):
    marker = tmp_path / "executed.txt"
    evil = f"open({str(marker)!r}, 'w').write('pwned')\n\ndef f():\n    open({str(marker)!r}, 'w').write('pwned')\n"
    repo_id = add_repo(client, {"evil.py": evil, "__init__.py": evil})
    assert repo_info(client, repo_id)["semantic"]["status"] == "ready" and not marker.exists()
    assert database.get_db().code_chunks.count_documents({"path": "evil.py", "name": "f"}) == 1   # it WAS indexed (as text)


def test_symlinked_files_are_never_read(client, logged_in, concept, repo_storage, tmp_path, monkeypatch):
    """Even if a link got into the stored copy, the indexer refuses to follow it out of the repository."""
    secret = tmp_path / "secret.py"
    secret.write_text("def stolen_secret():\n    return 'TOP-SECRET-VALUE'\n")
    monkeypatch.setattr(settings, "SEMANTIC_INDEXING", False)
    repo_id = add_repo(client, {"a.py": "def a():\n    pass\n"})
    from bson import ObjectId
    db = database.get_db()
    repo = db.repositories.find_one({"_id": ObjectId(repo_id)})
    current = repo_storage / str(repo["user_id"]) / repo_id / "current"
    (current / "link.py").symlink_to(secret)
    db.repository_files.insert_one({"repo_id": repo["_id"], "user_id": repo["user_id"], "path": "link.py", "size": 40, "language": "Python"})
    SemanticService(db, get_service().storage).index_repository(str(repo["user_id"]), repo_id)
    sem = repo_info(client, repo_id)["semantic"]
    assert sem["status"] == "ready" and {"reason": "not a regular file", "count": 1} in sem["skipped"]
    assert not any("TOP-SECRET" in (d.get("code") or "") for d in db.code_chunks.find({}))


# ================================================================ lifecycle: update, delete, races
def test_reupload_replaces_the_index(client, logged_in, concept):
    repo_id = add_repo(client)
    assert "check_credentials" in names(search(client, "authentication"))
    r = upload(client, data=make_zip({"charts.py": CHARTS_PY}), path=f"/api/repositories/{repo_id}/reupload")
    assert r.status_code == 202
    sem = repo_info(client, repo_id)["semantic"]
    assert sem["status"] == "ready" and sem["indexed_version"] == 2 and sem["files"] == 1
    assert search(client, "authentication").json()["results"] == []                            # old code is gone from search
    assert names(search(client, "draw a chart")) == ["render_chart"]
    db = database.get_db()
    assert db.code_chunks.distinct("path") == ["charts.py"] and len(db.code_chunks.distinct("generation")) == 1


def test_delete_removes_chunks_and_index_files(client, logged_in, concept, repo_storage):
    repo_id = add_repo(client)
    from bson import ObjectId
    db = database.get_db()
    assert db.code_chunks.count_documents({"repo_id": ObjectId(repo_id)}) > 0
    assert any(p.name in ("index.faiss", "vectors.npy") for p in repo_storage.rglob("*"))
    r = client.delete(f"/api/repositories/{repo_id}")
    assert r.status_code == 200 and r.json()["removed"]["code_chunks"] > 0
    assert db.code_chunks.count_documents({}) == 0
    assert not any(repo_storage.rglob("*")) or all(p.is_dir() for p in repo_storage.rglob("*")) and not list(repo_storage.glob("*/*"))
    assert search(client, "authentication").json()["searched"]["repositories"] == 0


def test_index_is_not_built_from_a_repository_that_changed_meanwhile(client, logged_in, monkeypatch, concept, repo_storage):
    """If a newer version arrives while an old build is running, the old build is thrown away instead of replacing the index."""
    class Racing(ConceptEmbedder):
        def encode(self, texts):
            database.get_db().repositories.update_one({}, {"$inc": {"version": 1}})
            return super().encode(texts)
    monkeypatch.setattr(embeddings, "get_embedder", lambda: Racing())
    repo_id = add_repo(client)
    assert database.get_db().code_chunks.count_documents({}) == 0
    assert not any(p.name in ("index.faiss", "vectors.npy", "meta.json") for p in repo_storage.rglob("*"))
    assert not any(p.name.startswith(".semantic-staging") for p in repo_storage.rglob("*"))
    assert repo_info(client, repo_id)["semantic"].get("status") != "ready"


def test_index_cache_is_reused(client, logged_in, concept):
    add_repo(client)
    INDEX_CACHE._items.clear()
    search(client, "authentication")
    assert len(INDEX_CACHE._items) == 1
    key = next(iter(INDEX_CACHE._items))
    search(client, "login")
    assert next(iter(INDEX_CACHE._items)) == key and len(INDEX_CACHE._items) == 1


# ================================================================ recommender: TF-IDF kept, embeddings added
PROFILE = {"name": "Asha", "experience_level": "beginner", "skills": ["python", "jwt"], "interests": ["web development"]}


def test_without_embeddings_the_sprint1_blend_is_unchanged():
    issue, rec = make_issue(), Recommender()
    plain = rec.score_issue(PROFILE, issue, 0.4)
    assert plain["match_score"] == rec.score_issue(PROFILE, issue, 0.4, None)["match_score"]
    assert plain["semantic_similarity"] is None and plain["related_code"] == [] and plain["text_similarity"] == 0.4
    ranked = rec.recommend(PROFILE, [issue])
    assert ranked[0]["semantic_similarity"] is None


def test_semantic_blend_weights():
    assert abs(RULE_WEIGHT_SEM + TFIDF_WEIGHT_SEM + SEMANTIC_WEIGHT - 1.0) < 1e-9
    rec, issue = Recommender(), make_issue()
    low, high = rec.score_issue(PROFILE, issue, 0.5, 0.0), rec.score_issue(PROFILE, issue, 0.5, 1.0)
    assert high["match_score"] > low["match_score"] and high["semantic_similarity"] == 1.0
    assert "Issue text is semantically close to your skills and interests" in high["reasons"]
    assert "Issue text is semantically close to your skills and interests" not in low["reasons"]
    # TF-IDF still counts when embeddings are present
    assert rec.score_issue(PROFILE, issue, 1.0, 0.5)["match_score"] > rec.score_issue(PROFILE, issue, 0.0, 0.5)["match_score"]
    assert rec.score_issue(PROFILE, issue, 0.5, 1.0)["match_score"] <= 100


def test_semantic_similarity_scores_and_failure_fallback(concept):
    issues = [make_issue(1, "Handle expired JWT token in login", ()), make_issue(2, "Improve chart rendering", ())]
    sims = SemanticSimilarity(concept).scores(PROFILE, issues)
    assert sims[0] == 1.0 and sims[1] < 0.2
    assert profile_sentence(PROFILE) == "A beginner developer who knows python, jwt and is interested in web development."

    class Broken:
        model = "x"

        def encode(self, texts):
            raise RuntimeError("boom")
    assert SemanticSimilarity(Broken()).scores(PROFILE, issues) is None                     # never breaks a search
    assert SemanticSimilarity(concept).scores(PROFILE, []) == []


def recommend(client, issues, **body):
    client.app.dependency_overrides[get_github] = lambda: FakeGitHub(issues)
    return client.post("/api/recommendations", json={"skills": ["python", "jwt"], "interests": [], "experience_level": "beginner", **body})


AUTH_ISSUE = make_issue(11, "Handle expired JWT token in login", ("good first issue",), repo="acme/api")
CHART_ISSUE = make_issue(12, "Improve chart rendering", ("good first issue",), repo="acme/api")


def test_recommendations_preserve_tfidf_ranking_without_a_real_model(client, logged_in):
    issues = [AUTH_ISSUE, CHART_ISSUE, make_issue(13, "Add Django admin filter", ("help wanted",), topics=("django",))]
    r = recommend(client, issues)
    assert r.status_code == 200 and r.json()["meta"]["semantic_used"] is False
    got = [(x["issue_number"], x["match_score"]) for x in r.json()["recommendations"]]
    profile = {"name": "Asha Patel", "experience_level": "beginner", "skills": ["python", "jwt"], "interests": []}
    want = [(x["issue_number"], x["match_score"]) for x in Recommender().recommend(profile, issues)]
    assert got == want                                                                       # identical to Sprint 1 behaviour
    assert all(x["semantic_similarity"] is None and x["related_code"] == [] for x in r.json()["recommendations"])
    assert all(x["text_similarity"] is not None for x in r.json()["recommendations"])         # TF-IDF is still computed


def test_recommendations_use_embeddings_when_a_semantic_model_is_available(client, logged_in, concept):
    r = recommend(client, [AUTH_ISSUE, CHART_ISSUE])
    meta, recs = r.json()["meta"], {x["issue_number"]: x for x in r.json()["recommendations"]}
    assert meta["semantic_used"] is True and meta["embedding_model"] == "concept-1"
    assert recs[11]["semantic_similarity"] == 1.0 and recs[12]["semantic_similarity"] < 0.2
    assert recs[11]["text_similarity"] is not None                                           # TF-IDF part still present
    assert recs[11]["match_score"] > recs[12]["match_score"]


def test_embedding_trouble_never_breaks_recommendations(client, logged_in, monkeypatch, concept):
    monkeypatch.setattr(concept, "encode", lambda texts: (_ for _ in ()).throw(RuntimeError("boom")))
    r = recommend(client, [AUTH_ISSUE, CHART_ISSUE])
    assert r.status_code == 200 and r.json()["meta"]["semantic_used"] is False and len(r.json()["recommendations"]) == 2


def test_semantic_recommendations_can_be_switched_off(client, logged_in, concept, monkeypatch):
    monkeypatch.setattr(settings, "SEMANTIC_RECOMMENDATIONS", False)
    assert recommend(client, [AUTH_ISSUE]).json()["meta"]["semantic_used"] is False


def test_issue_recommendations_show_related_code_from_my_repositories(client, logged_in, concept):
    repo_id = add_repo(client, name="My API")
    r = recommend(client, [AUTH_ISSUE, CHART_ISSUE])
    recs = {x["issue_number"]: x for x in r.json()["recommendations"]}
    related = recs[11]["related_code"]
    assert related and related[0]["repo_name"] == "My API" and related[0]["repo_id"] == repo_id
    assert related[0]["path"] in ("app/security.py", "web/login.js") and related[0]["start_line"] >= 1 and len(related) <= 3
    assert recs[12]["related_code"][0]["qualified_name"] == "render_chart"
    assert r.json()["meta"]["related_code_found"] == 2
    # only metadata is stored and returned - never the user's code
    assert not any(k in related[0] for k in ("snippet", "code"))
    run = client.get(f"/api/recommendations/{r.json()['run_id']}").json()
    assert "def check_credentials" not in json.dumps(run)


def test_related_code_never_uses_other_users_repositories(client, logged_in, concept):
    add_repo(client)
    other = second_user()
    other.app.dependency_overrides[get_github] = lambda: FakeGitHub([AUTH_ISSUE])
    r = other.post("/api/recommendations", json={"skills": ["python", "jwt"], "interests": [], "experience_level": "beginner"})
    assert r.status_code == 200 and r.json()["recommendations"][0]["related_code"] == []
    other.__exit__(None, None, None)


def test_no_related_code_with_the_offline_fallback_embedder(client, logged_in):
    add_repo(client)                                                                         # indexed with the hashing embedder
    r = recommend(client, [AUTH_ISSUE])
    assert r.json()["recommendations"][0]["related_code"] == [] and r.json()["meta"]["related_code_found"] == 0

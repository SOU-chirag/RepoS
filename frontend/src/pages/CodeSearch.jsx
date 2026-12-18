import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import Header from "../components/Header.jsx";
import { languageColor } from "../components/repo.jsx";
import { RequireLogin } from "../auth.jsx";

/* /search - search your own repositories by meaning ("Where is authentication handled?").
   The query, repository and filters live in the URL, so a search can be bookmarked or shared with yourself. */
export default function CodeSearch() {
  return <RequireLogin><CodeSearchInner /></RequireLogin>;
}

const EXAMPLES = [
  "Where is authentication handled?",
  "How are uploaded files validated?",
  "Code that talks to the database",
  "Where are emails sent?",
];
const KINDS = [["", "Any kind"], ["function", "Functions"], ["method", "Methods"], ["class", "Classes"], ["module", "Module headers"], ["snippet", "Other snippets"]];
const NOT_CODE = new Set(["HTML", "CSS", "SCSS", "Sass", "Less"]);          // detected for the language chart, but not searched
const PREVIEW_LINES = 12;

function readUrl() {
  const p = new URLSearchParams(window.location.search);
  return { q: p.get("q") || "", repo: p.get("repo") || "", language: p.get("language") || "", file: p.get("file") || "", kind: p.get("kind") || "" };
}

function buildQuery(f, limit) {
  const p = new URLSearchParams();
  p.set("q", f.q.trim());
  if (f.repo) p.set("repo", f.repo);
  if (f.language) p.set("language", f.language);
  if (f.file.trim()) p.set("file", f.file.trim());
  if (f.kind) p.set("kind", f.kind);
  if (limit) p.set("limit", String(limit));
  return p;
}

function CodeSnippet({ hit }) {
  const [all, setAll] = useState(false);
  const lines = hit.snippet.split("\n");
  const shown = all ? lines : lines.slice(0, PREVIEW_LINES);
  return (
    <>
      {/* React escapes the code, so a repository's contents can never inject HTML. */}
      <pre className="code" tabIndex={0} aria-label={`Code of ${hit.qualified_name || hit.path}`}>
        <code>{shown.map((line, i) => (
          <span className="code-line" key={i}><i className="code-no" aria-hidden="true">{hit.start_line + i}</i>{line || " "}{"\n"}</span>
        ))}</code>
      </pre>
      {lines.length > PREVIEW_LINES && (
        <button type="button" className="btn btn-outline btn-small" onClick={() => setAll(!all)}>
          {all ? "Show less" : `Show all ${lines.length} lines`}
        </button>
      )}
      {hit.truncated && all && <span className="muted small"> (long chunk, cut short)</span>}
    </>
  );
}

function Hit({ hit }) {
  const pct = Math.max(0, Math.min(100, Math.round(hit.score * 100)));
  return (
    <article className="card hit">
      <div className="hit-head">
        <span className={`kind kind-${hit.kind}`}>{hit.kind}</span>
        <h3 className="hit-name">{hit.qualified_name || hit.path.split("/").pop()}</h3>
        <span className="hit-score" title={`semantic ${hit.semantic_score}${hit.keyword_overlap ? ` + keyword bonus` : ""}`}>
          <span className="hit-bar" aria-hidden="true"><i style={{ width: `${pct}%` }} /></span>{pct}% match
        </span>
      </div>
      <div className="repo-line">
        <a href={`/repositories/${hit.repo_id}`}>{hit.repo_name}</a>
        <code>{hit.path}:{hit.start_line}–{hit.end_line}</code>
        <span><i className="swatch" style={{ background: languageColor(hit.language) }} aria-hidden="true" />{hit.language}</span>
      </div>
      <CodeSnippet hit={hit} />
    </article>
  );
}

function CodeSearchInner() {
  const initial = useRef(readUrl()).current;
  const [filters, setFilters] = useState(initial);
  const [repos, setRepos] = useState(null);
  const [info, setInfo] = useState(null);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState({});                      // repository ids that were just sent to be indexed
  const lastRun = useRef(null);

  const loadRepos = useCallback(async () => {
    try { setRepos((await api("/api/repositories")).repositories); } catch (err) { setError(err.message); }
  }, []);

  const run = useCallback(async (f) => {
    if (!f.q.trim()) { setError("Type what you are looking for."); return; }
    setLoading(true); setError(""); lastRun.current = f;
    window.history.replaceState(null, "", `/search?${buildQuery(f)}`);
    try { setData(await api(`/api/search/code?${buildQuery(f, 20)}`)); } catch (err) { setData(null); setError(err.message); }
    setLoading(false);
  }, []);

  useEffect(() => {
    loadRepos();
    api("/api/search/info").then(setInfo).catch(() => {});
    if (initial.q) run(initial);
  }, []);                                                   // eslint-disable-line react-hooks/exhaustive-deps

  // While repositories are being indexed, refresh their status and then repeat the last search.
  const indexing = (repos || []).some((r) => r.semantic && r.semantic.status === "indexing");
  useEffect(() => {
    if (!indexing) return undefined;
    const t = setInterval(loadRepos, 2000);
    return () => clearInterval(t);
  }, [indexing, loadRepos]);
  const wasIndexing = useRef(false);
  useEffect(() => {
    if (wasIndexing.current && !indexing && lastRun.current) run(lastRun.current);
    wasIndexing.current = indexing;
  }, [indexing, run]);

  const set = (key) => (e) => setFilters((f) => ({ ...f, [key]: e.target.value, ...(key === "repo" ? { language: "" } : {}) }));
  const submit = (e) => { e.preventDefault(); run(filters); };
  const tryExample = (q) => { const f = { ...filters, q }; setFilters(f); run(f); };

  async function indexNow(id) {
    setBusy((b) => ({ ...b, [id]: true }));
    try { await api(`/api/repositories/${encodeURIComponent(id)}/reindex`, { method: "POST" }); await loadRepos(); }
    catch (err) { setError(err.message); }
    setBusy((b) => ({ ...b, [id]: false }));
  }

  const readyRepos = (repos || []).filter((r) => r.status === "ready");
  const scoped = filters.repo ? readyRepos.filter((r) => r.id === filters.repo) : readyRepos;
  const languages = [...new Set(scoped.flatMap((r) => (r.languages || []).map((l) => l.name)))].filter((n) => !NOT_CODE.has(n)).sort();
  const nothingYet = repos && repos.length === 0;
  const results = data ? data.results : [];

  return (
    <>
      <Header />
      <main className="container repos-page search-page">
        <div className="repos-head">
          <div>
            <h1>Search your code</h1>
            <p className="muted">Describe what the code does, in plain words. RepoLens finds it by meaning, not just by matching names.</p>
          </div>
        </div>

        {info && info.available && !info.semantic && (
          <div className="banner" role="note">
            Offline matching mode: without the Sentence Transformers package RepoLens can only match word pieces (a smarter keyword search).
            Install it for real meaning-based search: <code>pip install sentence-transformers</code>, then re-index your repositories.
          </div>
        )}
        {info && !info.available && <div className="banner banner-error" role="alert">{info.message}</div>}
        {error && <div className="banner banner-error" role="alert">{error}</div>}

        <form className="card search-form" onSubmit={submit} role="search">
          <div className="search-row">
            <label htmlFor="code-q" className="sr-only">What are you looking for?</label>
            <input id="code-q" type="search" placeholder="e.g. Where is authentication handled?" value={filters.q} maxLength={300}
              onChange={set("q")} autoFocus />
            <button className="btn btn-primary" type="submit" disabled={loading}>{loading ? "Searching..." : "Search"}</button>
          </div>
          <div className="examples">
            <span className="muted small">Try:</span>
            {EXAMPLES.map((ex) => <button type="button" className="example" key={ex} onClick={() => tryExample(ex)}>{ex}</button>)}
          </div>
          <div className="filter-grid">
            <div className="field">
              <label htmlFor="f-repo">Repository</label>
              <select id="f-repo" value={filters.repo} onChange={set("repo")}>
                <option value="">All my repositories</option>
                {readyRepos.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="f-lang">Language</label>
              <select id="f-lang" value={filters.language} onChange={set("language")}>
                <option value="">Any language</option>
                {languages.map((l) => <option key={l} value={l}>{l}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="f-file">File <small>(path contains; * and ? work)</small></label>
              <input id="f-file" type="text" placeholder="e.g. auth or src/*.py" value={filters.file} maxLength={100} onChange={set("file")} />
            </div>
            <div className="field">
              <label htmlFor="f-kind">Kind</label>
              <select id="f-kind" value={filters.kind} onChange={set("kind")}>
                {KINDS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
              </select>
            </div>
          </div>
        </form>

        {nothingYet && (
          <div className="card"><p>You have no repositories yet. <a href="/repositories">Add one</a> (ZIP or GitHub) and RepoLens will index it for search.</p></div>
        )}

        {data && data.not_searched.length > 0 && (
          <div className="banner" role="status">
            <strong>Not searched:</strong>
            <ul className="plain">{data.not_searched.map((n) => {
              const canIndex = !/being built|still being processed/.test(n.reason);
              return (
                <li key={n.id}>
                  <a href={`/repositories/${n.id}`}>{n.name}</a> - {n.reason}{" "}
                  {canIndex && <button type="button" className="btn btn-outline btn-small" disabled={busy[n.id]} onClick={() => indexNow(n.id)}>
                    {busy[n.id] ? "Starting..." : "Index now"}</button>}
                </li>
              );
            })}</ul>
          </div>
        )}

        {data && (
          <section aria-live="polite">
            <p className="muted" id="search-summary">
              {results.length === 0
                ? "No matching code found."
                : `${results.length} result${results.length === 1 ? "" : "s"}${data.total_found > results.length ? ` of ${data.total_found}` : ""}`}
              {` · searched ${data.searched.chunks.toLocaleString()} code pieces in ${data.searched.repositories} repositor${data.searched.repositories === 1 ? "y" : "ies"} (${data.took_ms} ms)`}
            </p>
            {results.length === 0 && data.searched.repositories > 0 && (
              <p className="muted">Try other words, fewer filters, or describe what the code <em>does</em> rather than what it is called.</p>
            )}
            {results.map((hit, i) => <Hit hit={hit} key={`${hit.repo_id}:${hit.path}:${hit.start_line}:${i}`} />)}
          </section>
        )}
      </main>
    </>
  );
}

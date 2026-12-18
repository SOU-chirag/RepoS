import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import Header from "../components/Header.jsx";
import PushToGitHub from "../components/PushToGitHub.jsx";
import RepoActions from "../components/RepoActions.jsx";
import SemanticIndexCard from "../components/SemanticIndexCard.jsx";
import { FrameworkChips, LanguageBar, StatusPill, fmtBytes, fmtDate, languageColor } from "../components/repo.jsx";
import { RequireLogin } from "../auth.jsx";

/* /repositories/<id>: everything RepoLens knows about one repository. Another user's id answers 404. */
export default function RepoDetail() {
  return <RequireLogin><RepoDetailInner /></RequireLogin>;
}

const PAGE = 100;

function RepoDetailInner() {
  const repoId = window.location.pathname.split("/").filter(Boolean)[1];
  const [repo, setRepo] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(null);
  const [files, setFiles] = useState({ total: 0, files: [] });
  const [query, setQuery] = useState("");
  const [token, setToken] = useState("");

  const loadRepo = useCallback(async () => {
    try { setRepo((await api(`/api/repositories/${encodeURIComponent(repoId)}`)).repository); setError(""); } catch (err) { setError(err.message); }
  }, [repoId]);

  const loadFiles = useCallback(async (offset = 0, q = query) => {
    try {
      const res = await api(`/api/repositories/${encodeURIComponent(repoId)}/files?limit=${PAGE}&offset=${offset}&q=${encodeURIComponent(q)}`);
      setFiles((prev) => (offset === 0 ? res : { ...res, files: [...prev.files, ...res.files] }));
    } catch (err) { /* the repository banner already explains */ }
  }, [repoId, query]);

  useEffect(() => { loadRepo(); }, [loadRepo]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("github") === "connected") {
      setNotice({ text: "GitHub connected. You can now push this project to your GitHub repositories." });
    } else if (params.get("github_error")) {
      setNotice({ text: params.get("github_error"), error: true });
    }
    if (params.has("github") || params.has("github_error")) {
      params.delete("github");
      params.delete("github_error");
      const qs = params.toString();
      window.history.replaceState({}, "", window.location.pathname + (qs ? "?" + qs : ""));
    }
  }, []);

  const processing = repo && (repo.status === "processing" || repo.status === "deleting" || (repo.push && repo.push.status === "running")
    || (repo.semantic && repo.semantic.status === "indexing"));
  useEffect(() => {
    if (!processing) return undefined;
    const t = setInterval(loadRepo, 2000);
    return () => clearInterval(t);
  }, [processing, loadRepo]);

  // Reload the file list whenever a (new) version becomes ready, or the search text changes.
  const version = repo ? repo.version : 0;
  const ready = repo && repo.status !== "processing";
  useEffect(() => {
    if (!ready || !version) return undefined;
    const t = setTimeout(() => loadFiles(0, query), 250);
    return () => clearTimeout(t);
  }, [ready, version, query]);                                                   // eslint-disable-line react-hooks/exhaustive-deps

  if (error && !repo) {
    return (<><Header /><main className="container repos-page"><p><a href="/repositories">&larr; My repositories</a></p><div className="banner banner-error" role="alert">{error}</div></main></>);
  }
  if (!repo) return (<><Header /><main className="container repos-page"><p className="muted">Loading...</p></main></>);

  const s = repo.stats || {};
  const gh = repo.github;
  return (
    <>
      <Header />
      <main className="container repos-page">
        <p><a href="/repositories">&larr; My repositories</a></p>
        <div className="repos-head">
          <div>
            <h1>{repo.name}</h1>
            <p className="muted">{gh ? <>Imported from <a href={gh.url} target="_blank" rel="noopener noreferrer">{gh.full_name}</a></> : "Uploaded as a ZIP file"}</p>
          </div>
          <div className="repos-head-actions">
            {repo.status === "ready" && <a className="btn btn-primary btn-small" href={`/repositories/${encodeURIComponent(repo.id)}/assistant`}>Ask the assistant</a>}
            <StatusPill status={repo.status} operation={repo.operation} />
          </div>
        </div>

        {error && <div className="banner banner-error" role="alert">{error}</div>}
        {notice && <div className={"banner" + (notice.error ? " banner-error" : "")} role="status">{notice.text}</div>}
        {repo.status === "failed" && <div className="banner banner-error" role="alert">{repo.status_message} Delete this repository and add it again.</div>}
        {repo.last_error && <div className="banner banner-error" role="alert">The last update failed: {repo.last_error.message} Your previous version is still in place.</div>}

        <section className="stat-grid">
          <div className="card stat"><div className="stat-value">{s.file_count ?? 0}</div><div className="muted">Files</div></div>
          <div className="card stat"><div className="stat-value">{fmtBytes(s.total_bytes)}</div><div className="muted">Unpacked size</div></div>
          <div className="card stat"><div className="stat-value stat-small">{repo.primary_language || "-"}</div><div className="muted">Main language</div></div>
          <div className="card stat"><div className="stat-value">{repo.version}</div><div className="muted">Version</div></div>
        </section>

        <div className="detail-grid">
          <div>
            <section className="card">
              <h2>Languages</h2>
              <LanguageBar languages={repo.languages} legend={0} />
              {repo.languages.length > 0 && (
                <div className="table-wrap"><table>
                  <thead><tr><th>Language</th><th>Files</th><th>Size</th><th>Share</th></tr></thead>
                  <tbody>{repo.languages.map((l) => (
                    <tr key={l.name}><td><i className="swatch" style={{ background: languageColor(l.name) }} aria-hidden="true" />{l.name}</td><td>{l.files}</td><td>{fmtBytes(l.bytes)}</td><td>{l.percent}%</td></tr>
                  ))}</tbody>
                </table></div>
              )}
            </section>

            <section className="card">
              <h2>Frameworks and tools</h2>
              {repo.frameworks.length === 0 ? <p className="muted">None detected from the project's manifest files.</p> : (
                <>
                  <FrameworkChips frameworks={repo.frameworks} max={50} />
                  <div className="table-wrap"><table>
                    <thead><tr><th>Name</th><th>Type</th><th>Found in</th></tr></thead>
                    <tbody>{repo.frameworks.map((f) => <tr key={f.name}><td>{f.name}</td><td className="cap">{f.kind}</td><td><code>{(f.evidence || []).join(", ")}</code></td></tr>)}</tbody>
                  </table></div>
                </>
              )}
            </section>

            <section className="card">
              <h2>Files <span className="muted count">{files.total}</span></h2>
              <div className="field">
                <label htmlFor="file-search" className="sr-only">Search files</label>
                <input id="file-search" type="text" placeholder="Search by file name or folder" value={query} onChange={(e) => setQuery(e.target.value)} />
              </div>
              {files.files.length === 0 ? <p className="muted">{repo.status === "processing" ? "Files will appear when processing has finished." : "No files match."}</p> : (
                <div className="table-wrap"><table>
                  <thead><tr><th>Path</th><th>Language</th><th>Size</th></tr></thead>
                  <tbody>{files.files.map((f) => <tr key={f.path}><td><code>{f.path}</code></td><td>{f.language || "-"}</td><td>{fmtBytes(f.size)}</td></tr>)}</tbody>
                </table></div>
              )}
              {files.files.length < files.total && <button type="button" className="btn btn-outline btn-small gap-top" onClick={() => loadFiles(files.files.length)}>Show more</button>}
            </section>
          </div>

          <aside>
            <section className="card">
              <h2>Details</h2>
              <dl className="facts">
                <dt>Added</dt><dd>{fmtDate(repo.created_at)}</dd>
                <dt>Last updated</dt><dd>{fmtDate(repo.last_synced_at)}</dd>
                {gh && <><dt>Branch</dt><dd>{gh.branch}</dd>
                  <dt>Commit</dt><dd>{gh.commit_sha ? <code>{gh.commit_sha.slice(0, 7)}</code> : "-"}</dd>
                  <dt>Visibility</dt><dd>{gh.private ? "Private" : "Public"}</dd>
                  {gh.description && <><dt>About</dt><dd>{gh.description}</dd></>}</>}
                {s.stripped_root && <><dt>Wrapper folder</dt><dd><code>{s.stripped_root}</code> was removed</dd></>}
              </dl>
              {s.skipped && s.skipped.length > 0 && (
                <details className="breakdown"><summary>Left out ({s.skipped.reduce((n, x) => n + x.count, 0)} files)</summary>
                  <ul>{s.skipped.map((x) => <li key={x.reason}>{x.count} × {x.reason}</li>)}</ul>
                </details>
              )}
              {repo.manifests.length > 0 && (
                <details className="breakdown"><summary>Manifest files read ({repo.manifests.length})</summary>
                  <ul>{repo.manifests.map((m) => <li key={m}><code>{m}</code></li>)}</ul>
                </details>
              )}
            </section>

            <SemanticIndexCard repo={repo} onChanged={(r) => setRepo(r)} onProblem={(text) => setNotice({ text, error: true })} />

            {repo.status === "ready" && <a className="btn btn-outline btn-small" href={"/api/repositories/"+repo.id+"/download"}>Download current ZIP</a>}
            <p className="muted">Repository ID <code>{repo.id}</code></p>
            <PushToGitHub key={repo.id} repo={repo} onStarted={(r) => setRepo(r)} />

            <section className="card">
              <h2>{repo.source === "github" ? "Pull from GitHub" : "Update"} or delete</h2>
              {repo.source === "github" && (
                <div className="field">
                  <label htmlFor="sync-token">Access token <small>(optional, used once; only needed for private repositories you did not connect)</small></label>
                  <input id="sync-token" type="password" autoComplete="off" spellCheck={false} value={token} onChange={(e) => setToken(e.target.value)} />
                </div>
              )}
              <RepoActions repo={repo} syncToken={token} onProblem={(text) => setNotice({ text, error: true })}
                onChanged={(r, message) => { setRepo(r); setNotice({ text: message }); }}
                onDeleted={() => window.location.assign("/repositories")} />
            </section>
          </aside>
        </div>
      </main>
    </>
  );
}

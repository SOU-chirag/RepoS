import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import AddRepository from "../components/AddRepository.jsx";
import Header from "../components/Header.jsx";
import RepoActions from "../components/RepoActions.jsx";
import { FrameworkChips, LanguageBar, StatusPill, fmtBytes, fmtDate, sourceLabel } from "../components/repo.jsx";
import { RequireLogin } from "../auth.jsx";

/* /repositories - "My repositories": add, view, update and delete the user's own repositories.
   The server only ever returns repositories that belong to the logged-in user. */
export default function Repositories() {
  return <RequireLogin><RepositoriesInner /></RequireLogin>;
}

function RepositoriesInner() {
  const [data, setData] = useState(null);                 // { repositories, limits, github }
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(null);             // { text, error }
  const timer = useRef(null);

  const load = useCallback(async () => {
    try { setData(await api("/api/repositories")); setError(""); } catch (err) { setError(err.message); }
  }, []);

  useEffect(() => {
    load();
    // Coming back from "Connect GitHub": show the result once, then tidy the address bar.
    const params = new URLSearchParams(window.location.search);
    if (params.get("github") === "connected") setNotice({ text: "GitHub connected. You can now import private repositories and push uploaded projects to GitHub." });
    if (params.get("github_error")) setNotice({ text: params.get("github_error"), error: true });
    if (params.has("github") || params.has("github_error") || params.has("tab")) window.history.replaceState({}, "", "/repositories");
  }, [load]);

  // While anything is being processed, check again every two seconds.
  const working = data && data.repositories.some((r) => r.status === "processing" || r.status === "deleting");
  useEffect(() => {
    if (!working) return undefined;
    timer.current = setInterval(load, 2000);
    return () => clearInterval(timer.current);
  }, [working, load]);

  const say = (text, isError = false) => setNotice({ text, error: isError });
  const replace = (repo, message) => {
    setData((d) => ({ ...d, repositories: [repo, ...d.repositories.filter((r) => r.id !== repo.id)] }));
    if (message) say(message);
  };

  const repos = data ? data.repositories : [];
  const limits = data ? data.limits : null;

  return (
    <>
      <Header />
      <main className="container repos-page">
        <div className="repos-head">
          <div>
            <h1>My repositories</h1>
            <p className="muted">Repositories you add here are private to your account. {limits && `You can keep up to ${limits.max_repositories}.`}</p>
          </div>
        </div>

        {error && <div className="banner banner-error" role="alert">{error}</div>}
        {notice && <div className={"banner" + (notice.error ? " banner-error" : "")} role="status">{notice.text} <button type="button" className="link-button" onClick={() => setNotice(null)}>Dismiss</button></div>}

        <div className="repos-grid">
          <AddRepository limits={limits} github={data && data.github} onAdded={replace} onGithubChange={load} />

          <section aria-labelledby="list-title">
            <h2 id="list-title" className="list-title">Your repositories {data && <span className="muted count">{repos.length}</span>}</h2>
            {!data && !error && <p className="muted">Loading...</p>}
            {data && repos.length === 0 && (
              <div className="card empty">
                <h3>Nothing here yet</h3>
                <p className="muted">Upload a ZIP of a project or import one from GitHub. RepoLens will unpack it, detect its languages and frameworks, and keep it here for you.</p>
              </div>
            )}
            <ul className="repo-list">
              {repos.map((repo) => (
                <RepoRow key={repo.id} repo={repo} limits={limits} onChanged={replace}
                  onDeleted={(r) => { setData((d) => ({ ...d, repositories: d.repositories.filter((x) => x.id !== r.id) })); say(`${r.name} was deleted.`); }}
                  onProblem={(text) => say(text, true)} />
              ))}
            </ul>
          </section>
        </div>
      </main>
    </>
  );
}

function RepoRow({ repo, limits, onChanged, onDeleted, onProblem }) {
  const s = repo.stats || {};
  return (
    <li className="card repo">
      <div className="repo-top">
        <div>
          <h3 className="repo-name"><a href={`/repositories/${repo.id}`}>{repo.name}</a></h3>
          <p className="repo-source muted small">
            {repo.source === "github" ? <a href={repo.github.url} target="_blank" rel="noopener noreferrer">{sourceLabel(repo)}</a> : sourceLabel(repo)}
            {repo.github && repo.github.private && <span className="tag">Private</span>}
            {repo.github && <span className="tag">Branch {repo.github.branch}</span>}
          </p>
        </div>
        <StatusPill status={repo.status} operation={repo.operation} />
      </div>

      {repo.status === "failed" && <div className="banner banner-error" role="alert">{repo.status_message || "This repository could not be processed."} Delete it and try again.</div>}
      {repo.last_error && <div className="banner banner-error" role="alert">The last update failed: {repo.last_error.message} Your previous version is still in place.</div>}

      {repo.status === "ready" || repo.last_error ? (
        <>
          <LanguageBar languages={repo.languages} />
          <FrameworkChips frameworks={repo.frameworks} />
          <dl className="repo-meta">
            <div><dt>Files</dt><dd>{s.file_count ?? 0}</dd></div>
            <div><dt>Size</dt><dd>{fmtBytes(s.total_bytes)}</dd></div>
            <div><dt>Version</dt><dd>{repo.version}</dd></div>
            <div><dt>Updated</dt><dd>{fmtDate(repo.last_synced_at || repo.updated_at)}</dd></div>
          </dl>
        </>
      ) : repo.status === "processing" ? (
        <p className="muted small">{repo.operation === "update" ? "Updating. The current copy stays available until the new one is ready." : "Unpacking and analysing. This usually takes a few seconds."}</p>
      ) : null}

      {repo.push && repo.push.status === "done" && repo.push.commit_sha && (
        <p className="muted small push-line">Last pushed to <a href={repo.push.branch_url} target="_blank" rel="noopener noreferrer">{repo.push.target} ({repo.push.branch})</a> on {fmtDate(repo.push.at)}</p>
      )}
      {repo.push && repo.push.status === "running" && <p className="muted small push-line">Pushing to {repo.push.target}...</p>}
      <div className="repo-foot">
        <a className="btn btn-outline btn-small" href={`/repositories/${repo.id}`}>View details</a>
        <RepoActions repo={repo} limits={limits} onChanged={onChanged} onDeleted={onDeleted} onProblem={onProblem} />
      </div>
    </li>
  );
}

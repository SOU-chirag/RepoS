import { useState } from "react";
import { api } from "../api.js";
import { fmtDate } from "./repo.jsx";

const LABEL = { ready: "Ready", indexing: "Indexing", failed: "Failed", none: "Not indexed" };

/* Sprint 3: state of the semantic search index of one repository, with a Re-index button. */
export default function SemanticIndexCard({ repo, onChanged, onProblem }) {
  const sem = repo.semantic || { status: "none" };
  const [busy, setBusy] = useState(false);
  const canIndex = repo.status === "ready" && sem.status !== "indexing";
  const outdated = sem.status === "ready" && sem.indexed_version != null && sem.indexed_version < repo.version;

  async function reindex() {
    setBusy(true);
    try {
      const res = await api(`/api/repositories/${encodeURIComponent(repo.id)}/reindex`, { method: "POST" });
      onChanged(res.repository);
    } catch (err) { onProblem(err.message); }
    setBusy(false);
  }

  return (
    <section className="card" id="search-index">
      <div className="card-title-row">
        <h2>Search index</h2>
        <span className={`status status-${sem.status === "ready" ? "ready" : sem.status === "failed" ? "failed" : "processing"}`} role="status">
          {sem.status === "indexing" ? <i className="status-spin" aria-hidden="true" /> : <i className="status-dot" aria-hidden="true" />}
          {LABEL[sem.status] || sem.status}
        </span>
      </div>
      {sem.status === "none" && <p className="muted">This repository has not been indexed for code search yet.</p>}
      {sem.status === "failed" && <div className="banner banner-error" role="alert">{sem.message}</div>}
      {outdated && <div className="banner" role="status">The index was built from an older version. Re-index to include the latest files.</div>}
      {sem.status === "ready" && (
        <dl className="facts">
          <dt>Code pieces</dt><dd>{sem.chunks.toLocaleString()}{sem.capped ? " (limit reached)" : ""}</dd>
          <dt>Files indexed</dt><dd>{sem.files}</dd>
          <dt>Model</dt><dd><code>{sem.model}</code></dd>
          <dt>Indexed</dt><dd>{fmtDate(sem.indexed_at)}</dd>
        </dl>
      )}
      {sem.skipped && sem.skipped.length > 0 && (
        <details className="breakdown"><summary>Files left out of the index</summary>
          <ul>{sem.skipped.map((x) => <li key={x.reason}>{x.count} × {x.reason}</li>)}</ul>
        </details>
      )}
      <div className="card-actions">
        {sem.status === "ready" && <a className="btn btn-primary btn-small" href={`/search?repo=${encodeURIComponent(repo.id)}`}>Search this repository</a>}
        <button type="button" className="btn btn-outline btn-small" disabled={!canIndex || busy} onClick={reindex}>
          {busy ? "Starting..." : sem.status === "none" ? "Build index" : "Re-index"}
        </button>
      </div>
    </section>
  );
}

import { useEffect, useRef, useState } from "react";
import GitHubCheck from "./GitHubCheck.jsx";
import FolderForm from "./FolderForm.jsx";
import { api } from "../api.js";

export default function AddRepository({ limits, github, onAdded, onGithubChange }) {
  const initialTab = new URLSearchParams(window.location.search).get("tab");
  const [mode, setMode] = useState(initialTab === "folder" || initialTab === "github" || initialTab === "zip" ? initialTab : "zip");
  async function disconnect() {
    try { await api("/api/repositories/github/connection", { method: "DELETE" }); } catch (err) { /* shown on next refresh */ }
    onGithubChange();
  }
  const uploadAuth = (tab) => <GitHubUploadAuth github={github} tab={tab} onDisconnect={disconnect} />;
  return (
    <section className="card add-repo" aria-labelledby="add-title">
      <h2 id="add-title">Add a repository</h2>
      <div className="seg" role="tablist" aria-label="How to add a repository">
        <button type="button" role="tab" id="tab-zip" aria-selected={mode === "zip"} aria-controls="panel-add" className={mode === "zip" ? "on" : ""} onClick={() => setMode("zip")}>Upload a ZIP</button>
        <button type="button" role="tab" id="tab-folder" aria-selected={mode === "folder"} aria-controls="panel-add" className={mode === "folder" ? "on" : ""} onClick={() => setMode("folder")}>Upload Folder</button>
        <button type="button" role="tab" id="tab-github" aria-selected={mode === "github"} aria-controls="panel-add" className={mode === "github" ? "on" : ""} onClick={() => setMode("github")}>Import from GitHub</button>
      </div>
      <div id="panel-add" role="tabpanel" aria-labelledby={"tab-"+mode}>
        {mode === "folder"
          ? <FolderForm limits={limits} githubBox={uploadAuth("folder")} />
          : mode === "zip"
            ? <ZipForm limits={limits} onAdded={onAdded} githubBox={uploadAuth("zip")} />
            : <GitHubForm github={github} onAdded={onAdded} onGithubChange={onGithubChange} />}
      </div>
    </section>
  );
}

function GitHubUploadAuth({ github, tab, onDisconnect }) {
  if (!github) return null;
  if (github.connected) {
    return (
      <p className="banner banner-ok">
        Signed in to GitHub as <strong>@{github.login}</strong> — ready to push after upload.{" "}
        <button type="button" className="link-button" onClick={onDisconnect}>Disconnect</button>
      </p>
    );
  }
  if (!github.oauth_available) return null;
  return (
    <div className="private-box">
      <p className="muted small" style={{ marginTop: 0, marginBottom: 8 }}>
        Want to push this upload directly to your GitHub? Sign in with GitHub now or on the next step.
      </p>
      <a className="btn btn-dark btn-small" href={`/api/auth/github/connect?next=${encodeURIComponent(`/repositories?tab=${tab}`)}`}>
        Sign in with GitHub
      </a>
    </div>
  );
}

function ZipForm({ limits, onAdded, githubBox }) {
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const maxMb = limits ? limits.max_upload_mb : 50;

  function choose(event) {
    const picked = event.target.files[0] || null;
    setError("");
    if (picked && !picked.name.toLowerCase().endsWith(".zip")) { setError("Please choose a .zip file."); setFile(null); return; }
    if (picked && picked.size > maxMb * 1024 * 1024) { setError(`That file is larger than ${maxMb} MB.`); setFile(null); return; }
    setFile(picked);
  }

  async function submit(event) {
    event.preventDefault();
    if (!file) { setError("Choose a ZIP file first."); return; }
    setBusy(true); setError("");
    const form = new FormData();
    form.append("file", file);
    if (name.trim()) form.append("name", name.trim());
    try {
      const res = await api("/api/repositories/upload", { method: "POST", body: form });
      setFile(null); setName("");
      if (input.current) input.current.value = "";
      onAdded(res.repository, "Upload received. RepoLens is unpacking and analysing it.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form noValidate onSubmit={submit}>
      <div className={"field" + (error ? " invalid" : "")}>
        <label htmlFor="zip-file">ZIP file <small>(up to {maxMb} MB)</small></label>
        <input id="zip-file" ref={input} type="file" accept=".zip,application/zip" onChange={choose} aria-describedby="zip-help" />
        <span className="field-error" role="alert">{error}</span>
      </div>
      <div className="field">
        <label htmlFor="zip-name">Name <small>(optional, defaults to the file name)</small></label>
        <input id="zip-name" type="text" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <p id="zip-help" className="muted small">Files are stored and analysed as plain data. Nothing inside the ZIP is ever run.</p>
      {githubBox}
      <button className="btn btn-primary" type="submit" disabled={busy}>{busy ? <><span className="spinner" /> Uploading</> : "Upload repository"}</button>
    </form>
  );
}

function GitHubForm({ github, onAdded, onGithubChange }) {
  const [url, setUrl] = useState("");
  const [branch, setBranch] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [existing, setExisting] = useState(null);
  const [busy, setBusy] = useState(false);
  const connected = github && github.connected;

  async function submit(event) {
    event.preventDefault();
    setError(""); setExisting(null);
    if (!url.trim()) { setError("Enter the repository URL, for example https://github.com/owner/repo"); return; }
    setBusy(true);
    try {
      const res = await api("/api/repositories/import", { method: "POST", body: JSON.stringify({ url: url.trim(), branch: branch.trim() || null, token: token.trim() || null }) });
      setUrl(""); setBranch(""); setToken("");
      onAdded(res.repository, "Import started. RepoLens is downloading a copy from GitHub.");
    } catch (err) {
      setError((err.fieldErrors && (err.fieldErrors.url || err.fieldErrors.token || err.fieldErrors.branch)) || err.message);
      if (err.data && err.data.existing_id) setExisting(err.data.existing_id);
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    try { await api("/api/repositories/github/connection", { method: "DELETE" }); } catch (err) { /* shown on next refresh */ }
    onGithubChange();
  }

  return (
    <form noValidate onSubmit={submit}>
      {connected && !token.trim() && <MyGithubRepos onPick={(full) => { setUrl(`https://github.com/${full}`); setError(""); }} />}
      <div className={"field" + (error ? " invalid" : "")}>
        <label htmlFor="gh-url">{connected ? "Or paste a repository URL" : "Repository URL"}</label>
        <input id="gh-url" type="text" inputMode="url" autoComplete="off" placeholder="https://github.com/owner/repo" value={url} onChange={(e) => setUrl(e.target.value)} />
        <span className="field-error" role="alert">
          {error}{existing && <> <a href={`/repositories/${existing}`}>Open it</a></>}
        </span>
      </div>
      <div className="field">
        <label htmlFor="gh-branch">Branch <small>(optional, defaults to the repository's main branch)</small></label>
        <input id="gh-branch" type="text" autoComplete="off" maxLength={200} value={branch} onChange={(e) => setBranch(e.target.value)} />
      </div>

      <details className="private-box" open>
        <summary>GitHub access · optional for public repositories</summary>
        <div className="private-body">
          {connected ? (
            <p className="banner">
              Using your connected GitHub account <strong>@{github.login}</strong> for private repositories.{" "}
              <button type="button" className="link-button" onClick={disconnect}>Disconnect</button>
            </p>
          ) : github && github.oauth_available ? (
            <p><a className="btn btn-outline btn-small" href="/api/auth/github/connect?next=%2Frepositories%3Ftab%3Dgithub">Connect GitHub account</a></p>
          ) : null}
          {!connected && github && github.oauth_available && (
            <p className="muted small">GitHub only offers one permission level for this kind of connection (<code>repo</code>), which technically includes write access. Imports only read files. Pushing requires separate confirmation. For the narrowest access use a token instead.</p>
          )}
          {!connected && !github?.oauth_available && <p className="muted small">GitHub sign-in is disabled on this server. Paste a public repository URL above or use a personal token to list your repositories.</p>}
          <div className="field">
            <label htmlFor="gh-token">{connected ? "Or use a personal access token for this import" : "Personal access token"} <small>(optional, used once and never stored)</small></label>
            <input id="gh-token" type="password" autoComplete="off" spellCheck={false} placeholder="github_pat_..." value={token} onChange={(e) => setToken(e.target.value)} />
            <span className="muted small">Best choice: a fine-grained token limited to this repository with <em>Contents: read-only</em>.</span>
          </div>
          <GitHubCheck token={token} connected={connected} onPick={name=>{setUrl(name);setBranch("");setError("");}}/>
        </div>
      </details>

      <p className="muted small">RepoLens downloads a copy. The repository on GitHub is never changed, and deleting it here does not touch it.</p>
      <button className="btn btn-primary" type="submit" disabled={busy}>{busy ? <><span className="spinner" /> Checking GitHub</> : "Import repository"}</button>
    </form>
  );
}

/* The user's own GitHub repositories (read with the account they signed in with) - click one to fill in the URL. */
function MyGithubRepos({ onPick }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    api("/api/repositories/github/repos").then((r) => setRows(r.repositories)).catch((e) => { setRows([]); setError(e.message); });
  }, []);
  const shown = (rows || []).filter((r) => r.full_name.toLowerCase().includes(q.trim().toLowerCase())).slice(0, 50);
  return (
    <div className="mine">
      <div className="field">
        <label htmlFor="mine-q">Your GitHub repositories</label>
        <input id="mine-q" type="search" placeholder="Search your repositories" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {error && <p className="field-error">{error}</p>}
      {rows === null ? <p className="muted small">Loading from GitHub...</p> : (
        <ul className="mine-list">
          {shown.map((r) => (
            <li key={r.full_name}>
              <button type="button" disabled={r.already_imported} onClick={() => onPick(r.full_name)}>
                <span>{r.full_name}</span>
                <span className="muted small">{r.already_imported ? "Already added" : r.private ? "Private" : r.language || ""}</span>
              </button>
            </li>
          ))}
          {shown.length === 0 && !error && <li className="muted small pad">No repositories match.</li>}
        </ul>
      )}
    </div>
  );
}

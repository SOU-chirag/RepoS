import { useEffect, useState } from "react";
import GitHubCheck from "./GitHubCheck.jsx";
import { api } from "../api.js";
import { fmtDate } from "./repo.jsx";

/* "Push to GitHub": the ONE place RepoLens writes to the user's GitHub. Nothing happens until the user ticks the
   confirmation box and presses the button. The safe default is a NEW branch, so the user's main branch is untouched. */
export default function PushToGitHub({ repo, onStarted }) {
  const fromGithub = repo.source === "github" && repo.github;
  const [conn, setConn] = useState(null);
  const [mine, setMine] = useState(null);                       // the user's GitHub repositories (loaded on demand)
  const [target, setTarget] = useState(fromGithub ? "original" : new URLSearchParams(location.search).has("folder") ? "new" : "other");     // original | other | new
  const [other, setOther] = useState("");
  const [newName, setNewName] = useState(repo.name.replace(/[^A-Za-z0-9._-]+/g, "-"));
  const [newPrivate, setNewPrivate] = useState(true);
  const [mode, setMode] = useState("new_branch");
  const [branch, setBranch] = useState("");
  const [message, setMessage] = useState("");
  const [removeMissing, setRemoveMissing] = useState(false);
  const [token, setToken] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => { api("/api/repositories/github/connection").then(setConn).catch(() => setConn({ connected: false })); }, []);
  useEffect(() => {
    if (target === "other" && conn && conn.connected && mine === null) {
      api("/api/repositories/github/repos").then((r) => setMine(r.repositories.filter((x) => x.can_push))).catch((e) => { setMine([]); setError(e.message); });
    }
  }, [target, conn, mine]);

  const running = repo.push && repo.push.status === "running";
  const targetLabel = target === "original" ? repo.github && repo.github.full_name : target === "new" ? `a new GitHub repository "${newName}"` : other || "the repository you choose";
  const canUse = conn && (conn.connected || token.trim());
  const connectHref = `/api/auth/github/connect?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;

  async function disconnect() {
    try { await api("/api/repositories/github/connection", { method: "DELETE" }); } catch (err) { /* refreshed below */ }
    setMine(null);
    setOther("");
    setSure(false);
    setConn((c) => (c ? { ...c, connected: false, login: null } : { connected: false }));
  }

  async function submit(event) {
    event.preventDefault();
    if (!sure || busy || running || !canUse) return;
    setError("");
    const body = { confirm: true, mode, message: message.trim() || null, delete_removed: target !== "new" && removeMissing, token: token.trim() || null };
    if (mode === "new_branch" && branch.trim()) body.new_branch = branch.trim();
    if (mode === "existing_branch" && branch.trim()) body.base_branch = branch.trim();
    if (target === "original") body.target = repo.github.full_name;
    if (target === "other") body.target = other;
    if (target === "new") { body.create = { name: newName.trim(), private: newPrivate }; body.mode = "existing_branch"; delete body.new_branch; }
    if (target !== "new" && !body.target) { setError("Choose which GitHub repository to push to."); return; }
    setBusy(true);
    try {
      const res = await api(`/api/repositories/${repo.id}/push`, { method: "POST", body: JSON.stringify(body) });
      setSure(false);
      setToken("");
      onStarted(res.repository);
    } catch (err) {
      setError((err.fieldErrors && Object.values(err.fieldErrors)[0]) || err.message);
    } finally { setBusy(false); }
  }

  const p = repo.push;
  return (
    <section className="card push">
      <h2>Push to GitHub</h2>
      <p className="muted small">Send this project to your own GitHub repository as a commit. RepoLens writes to GitHub only when you press the button below.</p>

      {p && p.status === "running" && <div className="banner" role="status"><span className="spinner" /> Pushing to {p.target}...</div>}
      {p && p.status === "done" && (
        <div className="banner banner-ok" role="status">
          {p.commit_sha ? <>Pushed {p.changed} file{p.changed === 1 ? "" : "s"}{p.deleted ? ` and removed ${p.deleted}` : ""} to <strong>{p.target}</strong> on branch{" "}
            <a href={p.branch_url} target="_blank" rel="noopener noreferrer">{p.branch}</a>. <a href={p.url} target="_blank" rel="noopener noreferrer">View the commit</a></> : p.message}
          {p.excluded && p.excluded.length > 0 && <div className="small">Not uploaded because they may hold secrets: {p.excluded.join(", ")}</div>}
          <div className="small muted">{fmtDate(p.at)}</div>
        </div>
      )}
      {p && p.status === "failed" && <div className="banner banner-error" role="alert">The last push failed: {p.message}</div>}

      {repo.status !== "ready" ? <p className="muted small">Pushing is available when the repository is ready.</p> : (
        <form noValidate onSubmit={submit} onChange={e=>{if(e.target.id!=="push-confirm") setSure(false);}}>
          <fieldset className="plain">
            <legend>Where to</legend>
            {fromGithub && <label className="choice"><input type="radio" name="t" checked={target === "original"} onChange={() => setTarget("original")} /> Its original repository <strong>{repo.github.full_name}</strong></label>}
            <label className="choice"><input type="radio" name="t" checked={target === "other"} onChange={() => setTarget("other")} /> One of my GitHub repositories</label>
            {target === "other" && (conn && conn.connected && !token.trim() ? (
              <div className="field indent">
                <label htmlFor="push-other" className="sr-only">Repository</label>
                <select id="push-other" value={other} onChange={(e) => setOther(e.target.value)}>
                  <option value="">{mine === null ? "Loading..." : "Choose a repository"}</option>
                  {(mine || []).map((r) => <option key={r.full_name} value={r.full_name}>{r.full_name}{r.private ? " (private)" : ""}</option>)}
                </select>
              </div>
            ) : (
              <div className="field indent">
                <label htmlFor="push-other-t" className="sr-only">Repository (owner/name)</label>
                <input id="push-other-t" type="text" placeholder="owner/repository" value={other} onChange={(e) => setOther(e.target.value)} />
              </div>
            ))}
            <label className="choice"><input type="radio" name="t" checked={target === "new"} onChange={() => setTarget("new")} /> A new GitHub repository</label>
            {target === "new" && (
              <div className="indent">
                <div className="field"><label htmlFor="push-name" className="sr-only">New repository name</label>
                  <input id="push-name" type="text" maxLength={100} value={newName} onChange={(e) => setNewName(e.target.value)} /></div>
                <label className="choice"><input type="checkbox" checked={newPrivate} onChange={(e) => setNewPrivate(e.target.checked)} /> Make it private {newPrivate ? "" : "— unchecked means PUBLIC"}</label>
              </div>
            )}
          </fieldset>

          {target !== "new" && (
            <fieldset className="plain">
              <legend>How</legend>
              <label className="choice"><input type="radio" name="m" checked={mode === "new_branch"} onChange={() => setMode("new_branch")} /> <span>On a new branch <small>Safe: your main branch is not touched</small></span></label>
              <label className="choice"><input type="radio" name="m" checked={mode === "existing_branch"} onChange={() => setMode("existing_branch")} /> <span>Straight onto an existing branch</span></label>
              <div className="field indent">
                <label htmlFor="push-branch" className="sr-only">Branch name</label>
                <input id="push-branch" type="text" autoComplete="off" value={branch} onChange={(e) => setBranch(e.target.value)}
                  placeholder={mode === "new_branch" ? "New branch name (optional, e.g. repolens/update-...)" : "Branch (empty = the default branch)"} />
              </div>
            </fieldset>
          )}

          <div className="field"><label htmlFor="push-msg">Commit message <small>(optional)</small></label>
            <input id="push-msg" type="text" maxLength={200} value={message} onChange={(e) => setMessage(e.target.value)} /></div>
          {target !== "new" && <label className="choice"><input type="checkbox" checked={removeMissing} onChange={(e) => setRemoveMissing(e.target.checked)} /> Also delete files on GitHub that are not in this copy</label>}

          {conn && (
            <div className="private-box">
              {conn.connected ? (
                <p className="banner banner-ok">
                  Signed in to GitHub as <strong>@{conn.login}</strong>.{" "}
                  <button type="button" className="link-button" onClick={disconnect} disabled={busy || running}>Disconnect</button>
                </p>
              ) : conn.oauth_available ? (
                <div className="field">
                  <a className="btn btn-dark btn-block" href={connectHref}>Sign in with GitHub</a>
                  <p className="muted small" style={{ marginTop: 6 }}>
                    Sign in with your GitHub account to choose an existing repository or create a new one, or paste a personal access token below.
                  </p>
                  <div className="divider"><span>or</span></div>
                </div>
              ) : null}

              <div className="field"><label htmlFor="push-token">{conn.connected ? "Override connected account with a token (optional)" : "GitHub token with write access"} <small>(used once, never stored)</small></label>
                <input id="push-token" type="password" autoComplete="off" spellCheck={false} value={token} onChange={(e) => {setToken(e.target.value);setOther("");setSure(false);}} />
                <p className="muted small">Use Contents read and write on an existing repository with an initial commit. {target==="new" && "Creating a repository also requires repository creation access. Alternatively, create one with a README on GitHub, then choose the existing repository."}</p>
                <GitHubCheck token={token} connected={conn.connected} onPick={name=>{setTarget("other");setOther(name);setSure(false);setRemoveMissing(false);}}/>
                {!canUse && <p className="banner">{conn.oauth_available ? "Sign in with GitHub or enter a personal access token above to enable Push to GitHub." : "Enter a token above to enable Push to GitHub."}</p>}</div>
            </div>
          )}

          <label className="choice confirm-box"><input type="checkbox" id="push-confirm" checked={sure} onChange={(e) => setSure(e.target.checked)} />
            <span>I understand RepoLens will write a commit to <strong>{targetLabel}</strong>{mode === "existing_branch" && target !== "new" ? " directly on that branch" : ""}.
              Review all files for credentials before pushing. {target==="new" && !newPrivate && <strong>This repository will be public.</strong>}</span></label>
          {error && <div className="banner banner-error" role="alert">{error}</div>}
          <button className="btn btn-primary" type="submit" disabled={!sure || busy || running || !canUse || (target==="other" && !other.trim())}>{busy || running ? <><span className="spinner" /> Pushing</> : "Push to GitHub"}</button>
        </form>
      )}
    </section>
  );
}

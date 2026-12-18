import { useRef, useState } from "react";
import { api } from "../api.js";

/* Update (re-upload a ZIP / sync from GitHub) and delete, shared by the list and the detail page.
   onChanged(repo, message) gets the repository the server returned; onDeleted(id) after a successful delete;
   onProblem(text) for errors. */
export default function RepoActions({ repo, limits, onChanged, onDeleted, onProblem, syncToken = "" }) {
  const picker = useRef(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const pushing = repo.push && repo.push.status === "running";
  const locked = repo.status === "processing" || repo.status === "deleting" || pushing || busy;

  async function reupload(event) {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    const maxMb = limits ? limits.max_upload_mb : 50;
    if (!file.name.toLowerCase().endsWith(".zip")) { onProblem("Please choose a .zip file."); return; }
    if (file.size > maxMb * 1024 * 1024) { onProblem(`That file is larger than ${maxMb} MB.`); return; }
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    try {
      const res = await api(`/api/repositories/${repo.id}/reupload`, { method: "POST", body: form });
      onChanged(res.repository, "New version received. The current copy stays until the update has finished.");
    } catch (err) { onProblem(err.message); } finally { setBusy(false); }
  }

  async function sync() {
    setBusy(true);
    try {
      const res = await api(`/api/repositories/${repo.id}/sync`, { method: "POST", body: JSON.stringify({ token: syncToken.trim() || null }) });
      onChanged(res.repository, "Sync started. RepoLens is downloading the latest copy from GitHub.");
    } catch (err) { onProblem(err.message); } finally { setBusy(false); }
  }

  async function remove() {
    setBusy(true);
    try {
      await api(`/api/repositories/${repo.id}`, { method: "DELETE" });
      onDeleted(repo);
    } catch (err) { onProblem(err.message); setConfirming(false); } finally { setBusy(false); }
  }

  if (confirming) {
    return (
      <div className="confirm" role="alertdialog" aria-label={`Delete ${repo.name}`}>
        <p>
          Delete <strong>{repo.name}</strong>? RepoLens removes its copy of the files and everything it learned about them.
          {repo.source === "github" ? " The repository on GitHub is not changed (anything you pushed there stays)." : " The ZIP on your computer is not affected, and neither is anything you pushed to GitHub."}
        </p>
        <div className="card-actions">
          <button type="button" className="btn btn-danger btn-small" onClick={remove} disabled={busy}>{busy ? "Deleting..." : "Delete repository"}</button>
          <button type="button" className="btn btn-outline btn-small" onClick={() => setConfirming(false)} disabled={busy}>Keep it</button>
        </div>
      </div>
    );
  }

  return (
    <div className="card-actions">
      {repo.source === "zip" ? (
        <>
          <input ref={picker} type="file" accept=".zip,application/zip" className="hidden" onChange={reupload} aria-label={`Choose a new ZIP for ${repo.name}`} />
          <button type="button" className="btn btn-outline btn-small" disabled={locked} onClick={() => picker.current && picker.current.click()}>Upload new version</button>
        </>
      ) : (
        <button type="button" className="btn btn-outline btn-small" disabled={locked} onClick={sync}>Pull latest from GitHub</button>
      )}
      <button type="button" className="btn btn-quiet btn-small" disabled={locked} onClick={() => setConfirming(true)}>Delete</button>
    </div>
  );
}

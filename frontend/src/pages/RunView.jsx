import { useEffect, useState } from "react";
import { api } from "../api.js";
import Header from "../components/Header.jsx";
import IssueCard from "../components/IssueCard.jsx";
import { RequireLogin } from "../auth.jsx";

/* /runs/<id>: re-opens one of the user's own past searches. The server answers 404 for anyone else's run. */
export default function RunView() {
  return <RequireLogin><RunViewInner /></RequireLogin>;
}

function RunViewInner() {
  const runId = window.location.pathname.split("/").filter(Boolean)[1];
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  useEffect(() => {
    api(`/api/recommendations/${encodeURIComponent(runId)}`).then(setRun).catch((err) => setError(err.message));
  }, [runId]);

  return (
    <>
      <Header />
      <main className="container run-view">
        <p><a href="/dashboard">&larr; Back to dashboard</a></p>
        {error && <div className="banner banner-error" role="alert">{error}</div>}
        {!run && !error && <p className="muted">Loading...</p>}
        {run && (
          <>
            <h1>Saved search</h1>
            <p className="muted">{run.meta.returned} issues from {run.meta.issues_considered} open issues in {run.meta.repos_searched} repositories</p>
            <div className="cards">
              {run.recommendations.map((rec) => (
                <IssueCard key={rec.issue_url} rec={rec} profileId={run.profile_id} runId={run._id} onToast={setToast} />
              ))}
            </div>
            {run.recommendations.length === 0 && <p className="muted">This search found no matching issues.</p>}
          </>
        )}
        <div className={"toast" + (toast ? "" : " hidden")} role="status" onClick={() => setToast("")}>{toast}</div>
      </main>
    </>
  );
}

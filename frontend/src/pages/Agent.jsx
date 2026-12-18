import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import Header from "../components/Header.jsx";
import { RunStatus } from "../components/agent.jsx";
import { fmtDate } from "../components/repo.jsx";
import { RequireLogin } from "../auth.jsx";

/* /agent: start a contribution-agent run and see your earlier runs. */
export default function Agent() {
  return <RequireLogin><AgentInner /></RequireLogin>;
}

function AgentInner() {
  const [runs, setRuns] = useState(null);
  const [info, setInfo] = useState(null);
  const [goal, setGoal] = useState("");
  const [mode, setMode] = useState("interactive");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try { setRuns((await api("/api/agent/runs")).runs); } catch (err) { setError(err.message); }
  }, []);
  useEffect(() => { load(); api("/api/agent/info").then(setInfo).catch(() => {}); }, [load]);

  async function start(e) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const res = await api("/api/agent/runs", { method: "POST", body: JSON.stringify({ goal: goal.trim(), mode }) });
      window.location.href = `/agent/${res.run.id}`;
    } catch (err) { setError(err.message); setBusy(false); }
  }

  async function remove(id) {
    try { await api(`/api/agent/runs/${encodeURIComponent(id)}`, { method: "DELETE" }); await load(); } catch (err) { setError(err.message); }
  }

  return (
    <>
      <Header />
      <main className="container repos-page">
        <div className="repos-head">
          <div>
            <h1>Contribution agent</h1>
            <p className="muted">A team of AI agents finds a project for you, studies it, investigates an issue, checks which skills you still need and
              writes a step-by-step plan. You approve the important choices. <strong>The agents only read, analyse and plan</strong> - they never
              change code, comment on GitHub or open pull requests.</p>
          </div>
        </div>
        {error && <div className="banner banner-error" role="alert">{error}</div>}
        {info && !info.enabled && <div className="banner banner-error">The agent engine is switched off on this server.</div>}

        <form className="card" onSubmit={start}>
          <h2>Start a run</h2>
          <div className="field">
            <label htmlFor="goal">What would you like to contribute to? <small>(optional)</small></label>
            <textarea id="goal" rows={2} maxLength={300} value={goal} onChange={(e) => setGoal(e.target.value)}
              placeholder="e.g. a Python web project where I can learn testing" />
          </div>
          <fieldset className="mode-choice">
            <legend>How should it work?</legend>
            <label><input type="radio" name="mode" value="interactive" checked={mode === "interactive"} onChange={() => setMode("interactive")} />
              {" "}<strong>Ask me first</strong> - I approve the repository, the issue and the final plan</label>
            <label><input type="radio" name="mode" value="auto" checked={mode === "auto"} onChange={() => setMode("auto")} />
              {" "}<strong>Quick run</strong> - take the best option at every step (you still see everything)</label>
          </fieldset>
          <p className="muted small">It uses your saved skills and interests (change them on the Dashboard). {info && info.llm ? "AI explanations are on." : "Explanations are rule-based (no LLM configured)."}</p>
          <button className="btn btn-primary" type="submit" disabled={busy || (info && !info.enabled)}>{busy ? "Starting..." : "Start the agents"}</button>
        </form>

        <h2>Your runs</h2>
        {runs && runs.length === 0 && <p className="muted">No runs yet.</p>}
        {(runs || []).map((r) => (
          <article className="card run-row" key={r.id}>
            <div>
              <a href={`/agent/${r.id}`}><strong>{r.summary && r.summary.plan_title ? r.summary.plan_title : r.goal || "Contribution search"}</strong></a>
              <div className="muted small">{fmtDate(r.created_at)} · {r.mode === "auto" ? "quick run" : "asks for approval"}
                {r.summary && r.summary.repository ? ` · ${r.summary.repository}` : ""}</div>
            </div>
            <div className="run-row-actions">
              <RunStatus run={r} />
              {!["running", "queued"].includes(r.status) && <button type="button" className="btn btn-outline btn-small" onClick={() => remove(r.id)}>Delete</button>}
            </div>
          </article>
        ))}
      </main>
    </>
  );
}

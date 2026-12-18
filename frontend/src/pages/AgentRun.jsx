import SaveIssue from "../components/SaveIssue.jsx";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import Header from "../components/Header.jsx";
import { CopyButton, Link, RunStatus, Stepper } from "../components/agent.jsx";
import { fmtDate } from "../components/repo.jsx";
import { RequireLogin } from "../auth.jsx";

/* /agent/<id>: follow one run, answer its approval questions, read what the agents found. */
export default function AgentRun() {
  return <RequireLogin><AgentRunInner /></RequireLogin>;
}

function Approval({ run, onDecide, busy }) {
  const p = run.pending_approval;
  const [choice, setChoice] = useState(p.options[0] ? p.options[0].id : null);
  const [feedback, setFeedback] = useState("");
  useEffect(() => { setChoice(p.options[0] ? p.options[0].id : null); setFeedback(""); }, [p.checkpoint, p.options.length]);
  const can = (d) => p.allowed.includes(d);
  const send = (decision, extra = {}) => onDecide({ checkpoint: p.checkpoint, decision, ...extra });
  return (
    <section className="card approval" aria-labelledby="approval-title">
      <h2 id="approval-title">Your decision: {p.message}</h2>
      {p.options.length > 0 && (
        <div role="radiogroup" aria-label="Options">
          {p.options.map((o) => (
            <label key={o.id} className={`option ${choice === o.id ? "selected" : ""}`}>
              <input type="radio" name="option" checked={choice === o.id} onChange={() => setChoice(o.id)} />
              <span>
                <strong>{o.title}</strong>
                {o.fit_score != null && <span className="pill"> fit {o.fit_score}/100</span>}
                {o.match_score != null && <span className="pill"> match {o.match_score}</span>}
                {o.difficulty && <span className="pill"> {o.difficulty}</span>}
                {o.language && <span className="pill"> {o.language}</span>}
                <span className="muted small block">{o.description || o.summary}</span>
                {(o.reasons || []).length > 0 && <span className="muted small block">Why: {o.reasons.join(" · ")}</span>}
                {(o.skills_to_learn || []).length > 0 && <span className="muted small block">You would learn: {o.skills_to_learn.join(", ")}</span>}
                <Link href={o.url}><span className="small">open on GitHub</span></Link>
              </span>
            </label>
          ))}
        </div>
      )}
      {p.options.map(o => <SaveIssue key={o.id} issue={{issue_url:o.url,issue_title:o.title,skills_to_learn:o.skills_to_learn,difficulty:o.difficulty}} />)}
      {p.checkpoint === "plan" && (
        <div className="field">
          <label htmlFor="fb">Want changes? Tell the agent <small>(e.g. "more tests", "keep it small")</small></label>
          <textarea id="fb" rows={2} maxLength={500} value={feedback} onChange={(e) => setFeedback(e.target.value)} />
        </div>
      )}
      <div className="card-actions">
        {can("choose") && <button className="btn btn-primary" disabled={busy || !choice} onClick={() => send("choose", { choice })}>
          {p.checkpoint === "repository" ? "Investigate this repository" : "Investigate this issue"}</button>}
        {can("approve") && <button className="btn btn-primary" disabled={busy} onClick={() => send("approve")}>Approve the plan</button>}
        {can("revise") && <button className="btn btn-outline" disabled={busy || !feedback.trim()} onClick={() => send("revise", { feedback })}>Revise with my feedback</button>}
        {can("rediscover") && <button className="btn btn-outline" disabled={busy} onClick={() => send("rediscover")}>Show me different repositories</button>}
        {can("other_repository") && <button className="btn btn-outline" disabled={busy} onClick={() => send("other_repository")}>Try another repository</button>}
        {can("reject") && <button className="btn btn-outline" disabled={busy} onClick={() => send("reject")}>{p.checkpoint === "plan" ? "Reject the plan" : "Stop"}</button>}
      </div>
    </section>
  );
}

const Bullets = ({ items }) => <ul>{items.map((t, i) => <li key={i}>{t}</li>)}</ul>;

function Results({ state }) {
  const { analysis: a, investigation: inv, skill_gap: gap, plan } = state;
  return (
    <>
      {a && a.full_name && (
        <details className="card" open>
          <summary><h2 className="inline">Repository: <Link href={a.url}>{a.full_name}</Link></h2></summary>
          <p>{a.ai_summary || a.readme_summary || a.description}</p>
          <p className="muted small">Health {a.health.score}/100 ({a.health.suitability}) · {a.stars.toLocaleString()} stars · last push {a.health.days_since_push} days ago
            · {a.structure.file_count} files · {a.languages.map((l) => `${l.name} ${l.percent}%`).join(", ")}</p>
          {a.frameworks.length > 0 && <p className="chips">{a.frameworks.map((f) => <span className="chip" key={f.name}>{f.name}</span>)}</p>}
          {a.health.problems.length > 0 && <div className="banner banner-error"><Bullets items={a.health.problems} /></div>}
          {a.guidelines.length > 0 && <><strong>What the maintainers ask for</strong><Bullets items={a.guidelines.map((g) => `${g.tag}: ${g.text}`)} /></>}
          {(a.setup_commands.length > 0 || a.test_commands.length > 0) && <><strong>Commands mentioned in the docs</strong> <span className="muted small">(read them before running anything)</span>
            <Bullets items={[...a.setup_commands, ...a.test_commands].map((c) => c)} /></>}
          {a.local_copy && <p className="muted small">You imported this repository as "{a.local_copy.name}": your copy is used for code search.</p>}
        </details>
      )}
      {inv && inv.issue && (
        <details className="card" open>
          <summary><h2 className="inline">Issue: <Link href={inv.issue.url}>#{inv.issue.number} {inv.issue.title}</Link></h2></summary>
          <p>{inv.ai_summary || inv.problem_summary}</p>
          <p className="muted small">Clarity: <strong>{inv.clarity.label}</strong> ({inv.clarity.score}/100){inv.clarity.missing.length ? ` · missing: ${inv.clarity.missing.join(", ")}` : ""}
            · Availability: <strong>{inv.claim.status.replace("_", " ")}</strong>{inv.blocker ? ` (${inv.blocker})` : ""}</p>
          {inv.claim.evidence.length > 0 && <Bullets items={inv.claim.evidence} />}
          {inv.maintainer_notes.map((n, i) => <blockquote key={i}><strong>{n.author}</strong> (maintainer): {n.text}</blockquote>)}
          {inv.relevant_code.length > 0 && (
            <>
              <strong>Where in the code ({inv.code_source === "local" ? "your imported copy" : "files fetched from GitHub"})</strong>
              {inv.relevant_code.map((c, i) => (
                <details key={i} className="breakdown"><summary><code>{c.path}:{c.start_line}-{c.end_line}</code> {c.name} <span className="muted small">score {c.score}</span></summary>
                  <pre className="code"><code>{c.snippet}</code></pre></details>
              ))}
            </>
          )}
        </details>
      )}
      {gap && gap.coverage != null && (
        <details className="card" open>
          <summary><h2 className="inline">Skill gap: {gap.coverage}% covered ({gap.gap_level})</h2></summary>
          {gap.have.length > 0 && <p><strong>You have:</strong> {gap.have.map((s) => s.skill).join(", ")}</p>}
          {gap.partial.length > 0 && <><strong>Probably yes - please confirm</strong><Bullets items={gap.partial.map((s) => `${s.skill}: ${s.evidence}`)} /></>}
          {gap.missing.length > 0 && <><strong>To learn</strong>
            <ul>{gap.missing.map((m) => <li key={m.skill}><strong>{m.skill}</strong> ({m.importance}) - {m.why}{" "}
              {m.resource && <Link href={m.resource.url}>{m.resource.title}</Link>}</li>)}</ul></>}
        </details>
      )}
      {plan && plan.steps && (
        <section className="card" aria-labelledby="plan-title">
          <h2 id="plan-title">{plan.title}</h2>
          <p className="muted small">Difficulty {plan.difficulty} · effort {plan.effort} · {state.plan_status === "approved" ? "approved" : state.plan_status === "rejected" ? "rejected" : "draft"}
            {plan.revision ? ` · revision ${plan.revision}` : ""}</p>
          <div className="banner" role="note">{plan.notice}</div>
          {plan.ai_notes && <blockquote><strong>Mentor notes:</strong> {plan.ai_notes}</blockquote>}
          {plan.risks.length > 0 && <div className="banner banner-error"><strong>Watch out</strong><Bullets items={plan.risks} /></div>}
          <ol className="plan-steps">{plan.steps.map((s) => (
            <li key={s.n}><span className="pill">{s.phase}</span> <strong>{s.title}</strong><Bullets items={s.details} /></li>
          ))}</ol>
          {plan.questions_for_maintainers.length > 0 && <><strong>Questions to ask in the issue</strong><Bullets items={plan.questions_for_maintainers} /></>}
          <div className="drafts">
            {plan.draft_comment && <div><strong>Draft comment</strong> <CopyButton text={plan.draft_comment} /><pre className="code"><code>{plan.draft_comment}</code></pre></div>}
            <div><strong>Branch name</strong> <CopyButton text={plan.branch_name} /> <code>{plan.branch_name}</code></div>
            <div><strong>PR title</strong> <CopyButton text={plan.pr_title} /> <code>{plan.pr_title}</code></div>
            <div><strong>PR description</strong> <CopyButton text={plan.pr_description} /><pre className="code"><code>{plan.pr_description}</code></pre></div>
          </div>
        </section>
      )}
    </>
  );
}

function AgentRunInner() {
  const runId = window.location.pathname.split("/").filter(Boolean)[1];
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);

  const load = useCallback(async () => {
    try { setRun((await api(`/api/agent/runs/${encodeURIComponent(runId)}`)).run); setError(""); } catch (err) { setError(err.message); }
  }, [runId]);

  useEffect(() => { load(); }, [load]);
  const working = run && ["queued", "running"].includes(run.status);
  useEffect(() => {                                    // poll only while the agents are working
    if (!working) return undefined;
    timer.current = setInterval(load, 2000);
    return () => clearInterval(timer.current);
  }, [working, load]);

  async function post(path, body) {
    setBusy(true); setError("");
    try { await api(`/api/agent/runs/${encodeURIComponent(runId)}/${path}`, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) }); await load(); }
    catch (err) { setError(err.message); await load(); }
    setBusy(false);
  }

  const s = run && run.state;
  return (
    <>
      <Header />
      <main className="container repos-page">
        <p><a href="/agent">← All runs</a></p>
        {error && <div className="banner banner-error" role="alert">{error}</div>}
        {!run && !error && <p className="muted">Loading...</p>}
        {run && (
          <>
            <div className="repos-head">
              <div>
                <h1>{run.goal || "Contribution search"}</h1>
                <p className="muted small">Started {fmtDate(run.created_at)} · {run.mode === "auto" ? "quick run" : "asks for approval"}</p>
              </div>
              <div className="run-row-actions">
                <RunStatus run={run} />
                {["queued", "running", "awaiting_approval"].includes(run.status) &&
                  <button type="button" className="btn btn-outline btn-small" disabled={busy} onClick={() => post("cancel")}>Cancel</button>}
              </div>
            </div>
            <Stepper state={s} />
            {run.status === "running" && <p className="muted" aria-live="polite"><i className="status-spin" aria-hidden="true" /> The agents are working ({run.stage.replace(/_/g, " ")})...</p>}
            {run.status === "no_results" && <div className="banner">The agents found no suitable repository. Try different skills or a broader goal.</div>}
            {run.status === "failed" && run.error && (
              <div className="banner banner-error" role="alert">
                {run.error.message}{" "}
                {run.error.retryable && <button type="button" className="btn btn-outline btn-small" disabled={busy} onClick={() => post("retry")}>Retry from where it stopped</button>}
              </div>
            )}
            {run.status === "awaiting_approval" && run.pending_approval && <Approval run={run} busy={busy} onDecide={(b) => post("decision", b)} />}
            {s && <Results state={s} />}
            {s && s.warnings && s.warnings.length > 0 && <details className="card"><summary>Notes ({s.warnings.length})</summary><Bullets items={s.warnings} /></details>}
            {s && s.events && (
              <details className="card"><summary><h2 className="inline">Timeline ({s.events.length})</h2></summary>
                <ul className="timeline">{s.events.map((e, i) => <li key={i} className={`lvl-${e.level}`}><strong>{e.agent}</strong> {e.message}</li>)}</ul></details>
            )}
          </>
        )}
      </main>
    </>
  );
}

import SaveIssue from "./SaveIssue.jsx";
import { useState } from "react";
import { api } from "../api.js";

const BREAKDOWN_LABELS = {
  skill_match: ["Skill match", 40], interest_match: ["Interest match", 20], difficulty_fit: ["Difficulty fit", 25],
  repo_health: ["Project health", 10], issue_quality: ["Issue quality", 5],
};

/* React escapes all text automatically, so GitHub data can never inject HTML. */
export default function IssueCard({ rec, profileId, runId, onToast }) {
  const [thanked, setThanked] = useState(false);

  async function sendFeedback(helpful) {
    try {
      await api("/api/feedback", { method: "POST", body: JSON.stringify({ profile_id: profileId, run_id: runId, issue_url: rec.issue_url, helpful }) });
      setThanked(true);
    } catch (err) { onToast(err.message); }
  }

  return (
    <article className="card issue">
      <div className="score-wrap">
        <div className="score" style={{ "--p": rec.match_score }}><span>{Math.round(rec.match_score)}</span></div>
        <div className="score-label">match score</div>
      </div>
      <div>
        <h3 className="issue-title"><a href={rec.issue_url} target="_blank" rel="noopener noreferrer">{rec.issue_title}</a></h3>
        <div className="repo-line">
          <a href={rec.repo_url} target="_blank" rel="noopener noreferrer">{rec.repo_full_name}</a>
          {rec.repo_language ? <span>{rec.repo_language}</span> : null}
          <span>★ {rec.repo_stars.toLocaleString()}</span>
          <span>updated {rec.days_since_update} day(s) ago</span>
          <span className={"badge " + rec.difficulty}>{rec.difficulty}</span>
        </div>
        {rec.labels.length ? <div className="labels">{rec.labels.slice(0, 6).map((l) => <span className="label" key={l}>{l}</span>)}</div> : null}
        <ul className="reasons">{rec.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        {rec.related_code && rec.related_code.length > 0 ? (
          <div className="related" data-testid="related-code">
            <strong>Related code in your repositories:</strong>
            <ul>{rec.related_code.map((c) => (
              <li key={`${c.repo_id}:${c.path}:${c.start_line}`}>
                <a href={`/repositories/${c.repo_id}`}><code>{c.path}:{c.start_line}</code></a>
                {c.qualified_name ? <> <span className="muted">{c.kind}</span> <code>{c.qualified_name}</code></> : null}
                <span className="muted"> in {c.repo_name}</span>
              </li>
            ))}</ul>
          </div>
        ) : null}
        {rec.skills_to_learn.length ? (
          <div className="learn"><strong>Skills to learn:</strong>{rec.skills_to_learn.map((s) => <span className="chip" key={s}>{s}</span>)}</div>
        ) : null}
        {rec.ai_summary ? <div className="ai-box"><strong>AI note: </strong>{rec.ai_summary}</div> : null}
        <details className="breakdown">
          <summary>Score breakdown</summary>
          {Object.entries(BREAKDOWN_LABELS).map(([key, [label, max]]) => (
            <div className="bar-row" key={key}>
              <span>{label}</span>
              <div className="bar"><i style={{ width: `${(rec.score_breakdown[key] / max) * 100}%` }} /></div>
              <span>{rec.score_breakdown[key]}/{max}</span>
            </div>
          ))}
          {rec.text_similarity != null || rec.semantic_similarity != null ? (
            <p className="muted small">
              Text similarity to your profile:{rec.text_similarity != null ? ` TF-IDF ${rec.text_similarity}` : ""}
              {rec.semantic_similarity != null ? ` · meaning (embeddings) ${rec.semantic_similarity}` : ""}
            </p>
          ) : null}
        </details>
        <div className="card-actions">
          <SaveIssue issue={rec} />
          <a className="btn btn-primary btn-small" href={rec.issue_url} target="_blank" rel="noopener noreferrer">Open on GitHub</a>
          {thanked ? <span className="thanks">Thanks for your feedback!</span> : (
            <>
              <button className="btn btn-outline btn-small fb" type="button" onClick={() => sendFeedback(true)}>👍 Helpful</button>
              <button className="btn btn-outline btn-small fb" type="button" onClick={() => sendFeedback(false)}>👎 Not helpful</button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}

import { useState } from "react";

/* Small pieces shared by the agent pages. */
const LABELS = { queued: "Queued", running: "Working", awaiting_approval: "Needs your decision", completed: "Done", no_results: "No results",
  cancelled: "Cancelled", rejected: "Plan rejected", failed: "Failed" };

export function RunStatus({ run }) {
  const tone = run.status === "completed" ? "ready" : ["failed", "cancelled", "rejected", "no_results"].includes(run.status) ? "failed" : "processing";
  return (
    <span className={`status status-${tone}`} role="status">
      {run.status === "running" || run.status === "queued" ? <i className="status-spin" aria-hidden="true" /> : <i className="status-dot" aria-hidden="true" />}
      {LABELS[run.status] || run.status}
    </span>
  );
}

/* Only https links are rendered as links (data from GitHub is never trusted to be a safe URL). */
export const safeUrl = (u) => (typeof u === "string" && u.startsWith("https://") ? u : null);

export function Link({ href, children }) {
  const url = safeUrl(href);
  return url ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : <>{children}</>;
}

export function CopyButton({ text, label = "Copy" }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" className="btn btn-outline btn-small" onClick={async () => {
      try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch (e) { /* clipboard blocked */ }
    }}>{done ? "Copied" : label}</button>
  );
}

const STEPS = [["candidates", "Discover"], ["analysis", "Analyse repo"], ["investigation", "Investigate issue"], ["skill_gap", "Skill gap"], ["plan", "Plan"]];

export function Stepper({ state }) {
  const done = (key) => state && state[key] && (Array.isArray(state[key]) ? state[key].length > 0 : Object.keys(state[key]).length > 0);
  return (
    <ol className="stepper" aria-label="Progress">
      {STEPS.map(([key, label]) => <li key={key} className={done(key) ? "done" : ""}><span aria-hidden="true">{done(key) ? "✓" : "•"}</span> {label}</li>)}
    </ol>
  );
}

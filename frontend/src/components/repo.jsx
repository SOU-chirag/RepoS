/* Small shared pieces for the My Repositories pages. */

export const fmtBytes = (n) => {
  if (n == null) return "-";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

export const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "-");

/* Colours for the language bar. Unknown languages get a stable colour derived from their name. */
const LANG_COLORS = {
  Python: "#3572a5", JavaScript: "#e0b81a", TypeScript: "#2b7489", Java: "#b07219", "C++": "#d6336c", C: "#6b7280",
  "C#": "#178600", Go: "#00add8", Rust: "#c2410c", PHP: "#6e5fa3", Ruby: "#cc342d", HTML: "#e34c26", CSS: "#7c3aed",
  SCSS: "#c6538c", Shell: "#4d8b31", Kotlin: "#a97bff", Swift: "#f05138", Dart: "#00b4ab", Vue: "#41b883", SQL: "#e38c00",
};
export function languageColor(name) {
  if (LANG_COLORS[name]) return LANG_COLORS[name];
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) % 360;
  return `hsl(${hash} 45% 42%)`;
}

export function StatusPill({ status, operation }) {
  const label = {
    processing: operation === "update" ? "Updating" : "Processing", ready: "Ready", failed: "Failed", deleting: "Deleting",
  }[status] || status;
  return (
    <span className={`status status-${status}`} role="status">
      {status === "processing" || status === "deleting" ? <i className="status-spin" aria-hidden="true" /> : <i className="status-dot" aria-hidden="true" />}
      {label}
    </span>
  );
}

/* One stacked bar: each segment is as wide as that language's share of the code. */
export function LanguageBar({ languages, legend = 4 }) {
  if (!languages || languages.length === 0) return <p className="muted small lang-none">No programming languages detected.</p>;
  const shown = languages.slice(0, legend);
  return (
    <div className="lang">
      <div className="lang-bar" role="img" aria-label={"Languages: " + languages.map((l) => `${l.name} ${l.percent}%`).join(", ")}>
        {languages.map((l) => <i key={l.name} style={{ width: `${Math.max(l.percent, 1.5)}%`, background: languageColor(l.name) }} title={`${l.name} ${l.percent}%`} />)}
      </div>
      {legend > 0 && <ul className="lang-legend">
        {shown.map((l) => (
          <li key={l.name}><i style={{ background: languageColor(l.name) }} aria-hidden="true" />{l.name} <span className="muted">{l.percent}%</span></li>
        ))}
        {languages.length > legend && <li className="muted">+{languages.length - legend} more</li>}
      </ul>}
    </div>
  );
}

export function FrameworkChips({ frameworks, max = 8 }) {
  if (!frameworks || frameworks.length === 0) return null;
  return (
    <ul className="fw-list" aria-label="Frameworks and tools">
      {frameworks.slice(0, max).map((f) => <li key={f.name} className={`fw fw-${f.kind}`} title={(f.evidence || []).join(", ")}>{f.name}</li>)}
      {frameworks.length > max && <li className="fw fw-more">+{frameworks.length - max}</li>}
    </ul>
  );
}

export function sourceLabel(repo) {
  if (repo.source === "github" && repo.github) return repo.github.full_name;
  return "ZIP upload";
}

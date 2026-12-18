import { useEffect, useState } from "react";
import { api } from "../api.js";

const KEY = "repolensAdminKey";           // the admin key lives in sessionStorage (cleared when the tab closes)
const adminHeaders = () => ({ "X-Admin-Key": sessionStorage.getItem(KEY) || "" });
const fmtDate = (iso) => new Date(iso).toLocaleString();
const fmtAgo = (iso) => {
  if (!iso) return "-";
  const secs = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  return secs < 5 ? "just now" : secs < 60 ? `${secs}s ago` : fmtDate(iso);
};

function Bars({ items, labelKey }) {
  if (!items.length) return <p className="muted">No data yet.</p>;
  const max = Math.max(1, ...items.map((i) => i.count));
  return items.map((i) => (
    <div className="bar-row" key={i[labelKey]}>
      <span>{i[labelKey]}</span>
      <div className="bar"><i style={{ width: `${(i.count / max) * 100}%` }} /></div>
      <span>{i.count}</span>
    </div>
  ));
}

function Table({ id, headers, rows, emptyText }) {
  return (
    <table id={id}>
      <thead><tr>{headers.map((h) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>
        {rows.length === 0 && <tr><td colSpan={headers.length} className="muted">{emptyText}</td></tr>}
        {rows.map((cells, r) => <tr key={r}>{cells.map((c, i) => <td key={i}>{c}</td>)}</tr>)}
      </tbody>
    </table>
  );
}

export default function Admin() {
  const [dash, setDash] = useState(null);        // { stats, runs, feedback }
  const [error, setError] = useState("");
  const [keyInput, setKeyInput] = useState("");

  const [online, setOnline] = useState(null);
  const [onlineUsers, setOnlineUsers] = useState([]);
  useEffect(() => {
    if (!dash) return;
    let active = true;
    let timer;
    async function refreshCount() {
      try {
        const data = await api("/api/admin/online", { headers: adminHeaders(), cache: "no-store" });
        if (active) {
          setOnline(data.online);
          setOnlineUsers(Array.isArray(data.users) ? data.users : []);
        }
      } catch {
        if (active) {
          setOnline(null);
          setOnlineUsers([]);
        }
      } finally {
        if (active) timer = setTimeout(refreshCount, 15000);
      }
    }
    refreshCount();
    return () => { active = false; clearTimeout(timer); };
  }, [dash]);

  async function load() {
    try {
      const [stats, runs, feedback] = await Promise.all([
        api("/api/admin/stats", { headers: adminHeaders() }),
        api("/api/admin/runs", { headers: adminHeaders() }),
        api("/api/admin/feedback", { headers: adminHeaders() }),
      ]);
      setDash({ stats, runs, feedback });
      setError("");
    } catch (err) {
      sessionStorage.removeItem(KEY);
      setDash(null);
      setError(err.status === 401 ? "Wrong admin key." : err.message);
    }
  }

  useEffect(() => { if (sessionStorage.getItem(KEY)) load(); }, []);

  function login(e) {
    e.preventDefault();
    setError("");
    sessionStorage.setItem(KEY, keyInput);
    load();
  }
  function logout(e) {
    e.preventDefault();
    sessionStorage.removeItem(KEY);
    setDash(null);
    setKeyInput("");
  }

  const s = dash && dash.stats;
  const helpfulTotal = s ? s.helpful_yes + s.helpful_no : 0;
  const cards = s ? [
    [online ?? "—", "Online users (last 60s)"],
    [s.total_profiles, "Profiles submitted"], [s.total_runs, "Recommendation runs"], [s.total_feedback, "Feedback entries"],
    [s.average_rating === null ? "-" : s.average_rating + " / 5", `Average rating (${s.rated_count} ratings)`],
    [helpfulTotal ? Math.round((s.helpful_yes / helpfulTotal) * 100) + "%" : "-", "Marked helpful"],
  ] : [];

  return (
    <>
      <header className="site-header">
        <div className="container header-inner">
          <a className="brand" href="/"><span className="brand-mark">R</span> RepoLens <small className="brand-sub">Admin</small></a>
          <nav className="nav"><a href="/">Back to site</a>{dash && <a href="#" id="logout" onClick={logout}>Log out</a>}</nav>
        </div>
      </header>

      <main className="container admin">
        {!dash && (
          <section className="card login-card" id="login-box">
            <h2>Admin login</h2>
            <p className="muted">Enter the ADMIN_KEY configured in the server's <code>.env</code> file.</p>
            <form id="login-form" onSubmit={login}>
              <div className="field"><label htmlFor="admin-key">Admin key</label>
                <input id="admin-key" type="password" autoComplete="current-password" value={keyInput} onChange={(e) => setKeyInput(e.target.value)} /></div>
              {error && <div className="banner banner-error" id="login-error" role="alert">{error}</div>}
              <button className="btn btn-primary" type="submit">Open dashboard</button>
            </form>
          </section>
        )}

        {dash && (
          <section id="dashboard">
            <h2>Dashboard</h2>
            <div className="stat-grid" id="stat-cards">
              {cards.map(([v, l]) => <div className="stat" key={l}><b>{v}</b><span>{l}</span></div>)}
            </div>
            <div className="card">
              <h3>Currently online users <span className="pill">{online ?? 0} active</span></h3>
              <div className="table-wrap">
                <Table id="online-users-table" headers={["User", "Account", "Level", "Current page", "Last active"]} emptyText="No users online in the last 60 seconds."
                  rows={onlineUsers.map((u) => [
                    <span className="status status-ready" key={u.id}><span className="status-dot" />{u.name || "User"}</span>,
                    [u.email, u.github_login ? `@${u.github_login}` : null].filter(Boolean).join(" · ") || "-",
                    u.experience_level || "-",
                    u.page ? <code>{u.page}</code> : "-",
                    <span title={u.last_online_at ? fmtDate(u.last_online_at) : ""}>{fmtAgo(u.last_online_at)}</span>,
                  ])} />
              </div>
            </div>
            <div className="admin-grid">
              <div className="card"><h3>Most requested skills</h3><div id="top-skills" className="bars"><Bars items={s.top_skills} labelKey="skill" /></div></div>
              <div className="card"><h3>Experience levels</h3><div id="levels" className="bars"><Bars items={s.experience_levels} labelKey="level" /></div></div>
            </div>
            <div className="card"><h3>Recent searches</h3><div className="table-wrap">
              <Table id="runs-table" headers={["When", "Name", "Level", "Skills", "Results"]} emptyText="No searches yet."
                rows={dash.runs.map((r) => [fmtDate(r.created_at), r.name, r.level, r.skills.join(", "), String(r.returned)])} />
            </div></div>
            <div className="card"><h3>Recent feedback</h3><div className="table-wrap">
              <Table id="feedback-table" headers={["When", "Rating", "Helpful", "Comment", "Issue"]} emptyText="No feedback yet."
                rows={dash.feedback.map((f) => [fmtDate(f.created_at), f.rating ? f.rating + "/5" : "-",
                  f.helpful === true ? "Yes" : f.helpful === false ? "No" : "-", f.comment || "-",
                  f.issue_url ? <a href={f.issue_url} target="_blank" rel="noopener noreferrer">view</a> : "-"])} />
            </div></div>
          </section>
        )}
      </main>
    </>
  );
}

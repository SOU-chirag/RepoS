import { useEffect, useState } from "react";
import { api } from "../api.js";
import ChipInput, { addChip } from "../components/ChipInput.jsx";
import Header from "../components/Header.jsx";
import { INTEREST_OPTIONS, SKILL_OPTIONS } from "../options.js";
import { RequireLogin, useAuth } from "../auth.jsx";

const fmtDate = (iso) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

export default function Dashboard() {
  return <RequireLogin><DashboardInner /></RequireLogin>;
}

function DashboardInner() {
  const { user, setUser } = useAuth();
  const [data, setData] = useState(null);          // { stats, recent_runs }
  const [error, setError] = useState("");
  const welcome = new URLSearchParams(window.location.search).get("welcome");

  useEffect(() => {
    api("/api/dashboard").then(setData).catch((err) => setError(err.message));
  }, []);

  const profileReady = user.skills.length > 0;

  return (
    <>
      <Header />
      <main className="container dash">
        <div className="dash-head">
          <div className="avatar">{user.avatar_url ? <img src={user.avatar_url} alt="" /> : user.name.slice(0, 1).toUpperCase()}</div>
          <div>
            <h1>{welcome ? "Welcome" : "Hello"}, {user.name}</h1>
            <p className="muted">
              {user.email || (user.github_login && `@${user.github_login} on GitHub`)}
              {user.github_login && user.email ? ` · GitHub: @${user.github_login}` : ""}
            </p>
          </div>
          <a className={"btn btn-primary" + (profileReady ? "" : " btn-disabled")} href={profileReady ? "/#find" : "#profile"}>Find issues</a>
        </div>

        {error && <div className="banner banner-error" role="alert">{error}</div>}
        {!profileReady && <div className="banner">Add at least one skill below to start getting recommendations.</div>}

        <section className="stat-grid">
          <a className="stat-link" href="/repositories"><Stat label="My repositories" value={data ? data.stats.repositories : "-"} /></a>
          <Stat label="Searches run" value={data ? data.stats.total_runs : "-"} />
          <Stat label="Feedback given" value={data ? data.stats.feedback_given : "-"} />
          <Stat label="Last search" value={data && data.stats.last_run_at ? fmtDate(data.stats.last_run_at) : "-"} small />
          <Stat label="Experience" value={user.experience_level} small capitalize />
        </section>

        <div className="dash-grid">
          <section className="card" id="profile">
            <h2>My profile</h2>
            <ProfileForm user={user} onSaved={setUser} />
          </section>

          <div>
            <section className="card">
              <h2>Recent searches</h2>
              {!data ? <p className="muted">Loading...</p> : data.recent_runs.length === 0 ? (
                <p className="muted">No searches yet. Save your skills and press "Find issues".</p>
              ) : (
                <ul className="run-list">
                  {data.recent_runs.map((run) => (
                    <li key={run.run_id}>
                      <a href={`/runs/${run.run_id}`}>
                        <strong>{run.top_title || "No matching issues"}</strong>
                        <span className="muted">{run.top_repo ? `${run.top_repo} · ` : ""}{run.returned} result(s){run.top_score != null ? ` · best match ${Math.round(run.top_score)}` : ""}</span>
                        <span className="muted small">{fmtDate(run.created_at)} · {run.skills.join(", ")}</span>
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            {user.has_password && (
              <section className="card gap-top">
                <h2>Password</h2>
                <PasswordForm />
              </section>
            )}
          </div>
        </div>
      </main>
    </>
  );
}

function Stat({ label, value, small, capitalize }) {
  return (
    <div className="card stat">
      <div className={"stat-value" + (small ? " stat-small" : "") + (capitalize ? " cap" : "")}>{value}</div>
      <div className="muted">{label}</div>
    </div>
  );
}

function ProfileForm({ user, onSaved }) {
  const [name, setName] = useState(user.name);
  const [level, setLevel] = useState(user.experience_level);
  const [skills, setSkills] = useState(user.skills);
  const [skillDraft, setSkillDraft] = useState("");
  const [interests, setInterests] = useState(user.interests);
  const [interestDraft, setInterestDraft] = useState("");
  const [bio, setBio] = useState(user.bio || "");
  const [errors, setErrors] = useState({});
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setErrors({}); setMessage(null);
    const finalSkills = addChip(skills, skillDraft, 10, (m) => setMessage({ text: m, error: true }));
    const finalInterests = addChip(interests, interestDraft, 5, (m) => setMessage({ text: m, error: true }));
    setSkills(finalSkills); setSkillDraft(""); setInterests(finalInterests); setInterestDraft("");
    setBusy(true);
    try {
      const res = await api("/api/users/me", { method: "PATCH", body: JSON.stringify({ name: name.trim(), experience_level: level, skills: finalSkills, interests: finalInterests, bio }) });
      onSaved(res.user);
      setSkills(res.user.skills); setInterests(res.user.interests);       // show the cleaned-up values (e.g. "js" -> "javascript")
      setMessage({ text: "Profile saved.", error: false });
    } catch (err) {
      setErrors(err.fieldErrors || {});
      setMessage({ text: err.message, error: true });
    } finally {
      setBusy(false);
    }
  }

  const invalid = (key) => (errors[key] ? " invalid" : "");
  return (
    <form noValidate onSubmit={submit}>
      <div className={"field" + invalid("name")}>
        <label htmlFor="p-name">Name</label>
        <input id="p-name" type="text" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        <span className="field-error">{errors.name || ""}</span>
      </div>
      <div className={"field" + invalid("experience_level")}>
        <label htmlFor="p-level">Experience level</label>
        <select id="p-level" value={level} onChange={(e) => setLevel(e.target.value)}>
          <option value="beginner">Beginner - learning, few projects</option>
          <option value="intermediate">Intermediate - built several projects</option>
          <option value="advanced">Advanced - comfortable with large codebases</option>
        </select>
      </div>
      <div className={"field" + invalid("skills")}>
        <label htmlFor="p-skills">Skills <small>(Enter or comma to add, max 10)</small></label>
        <ChipInput boxId="p-skills-chips" inputId="p-skills" listId="p-skill-options" placeholder="e.g. Python, Django" values={skills} draft={skillDraft} max={10}
          onValues={setSkills} onDraft={setSkillDraft} onLimit={(m) => setMessage({ text: m, error: true })} options={SKILL_OPTIONS} />
        <span className="field-error">{errors.skills || ""}</span>
      </div>
      <div className={"field" + invalid("interests")}>
        <label htmlFor="p-interests">Interests <small>(max 5)</small></label>
        <ChipInput boxId="p-interests-chips" inputId="p-interests" listId="p-interest-options" placeholder="e.g. devops" values={interests} draft={interestDraft} max={5}
          onValues={setInterests} onDraft={setInterestDraft} onLimit={(m) => setMessage({ text: m, error: true })} options={INTEREST_OPTIONS} />
        <span className="field-error">{errors.interests || ""}</span>
      </div>
      <div className={"field" + invalid("bio")}>
        <label htmlFor="p-bio">About you <small>(optional, max 300 characters)</small></label>
        <textarea id="p-bio" rows={3} maxLength={300} value={bio} onChange={(e) => setBio(e.target.value)} />
        <span className="field-error">{errors.bio || ""}</span>
      </div>
      {message && <div className={"banner" + (message.error ? " banner-error" : "")} role="status">{message.text}</div>}
      <button className="btn btn-primary" type="submit" disabled={busy}>{busy ? <span className="spinner" /> : "Save profile"}</button>
    </form>
  );
}

function PasswordForm() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [errors, setErrors] = useState({});
  const [message, setMessage] = useState(null);

  async function submit(event) {
    event.preventDefault();
    setErrors({}); setMessage(null);
    try {
      const res = await api("/api/users/me/password", { method: "POST", body: JSON.stringify({ current_password: current, new_password: next }) });
      setMessage({ text: res.message, error: false });
      setCurrent(""); setNext("");
    } catch (err) {
      setErrors(err.fieldErrors || {});
      setMessage({ text: err.message, error: true });
    }
  }

  return (
    <form noValidate onSubmit={submit}>
      <div className="field">
        <label htmlFor="pw-current">Current password</label>
        <input id="pw-current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      </div>
      <div className={"field" + (errors.new_password ? " invalid" : "")}>
        <label htmlFor="pw-new">New password</label>
        <input id="pw-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
        <span className="field-error">{errors.new_password || ""}</span>
      </div>
      {message && <div className={"banner" + (message.error ? " banner-error" : "")} role="status">{message.text}</div>}
      <button className="btn btn-outline" type="submit">Change password</button>
    </form>
  );
}

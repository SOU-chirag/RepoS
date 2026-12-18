import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import ChipInput, { addChip } from "../components/ChipInput.jsx";
import Header from "../components/Header.jsx";
import IssueCard from "../components/IssueCard.jsx";
import { useAuth } from "../auth.jsx";
import { INTEREST_OPTIONS, SKILL_OPTIONS } from "../options.js";


export default function Home() {
  const { user } = useAuth();                      // undefined = checking, null = logged out, object = logged in
  const [level, setLevel] = useState("beginner");
  const [skills, setSkills] = useState([]);
  const [skillDraft, setSkillDraft] = useState("");
  const [interests, setInterests] = useState([]);
  const [interestDraft, setInterestDraft] = useState("");
  const [useAi, setUseAi] = useState(false);
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState(null);           // last API response
  const [difficulty, setDifficulty] = useState("all");
  const [sortBy, setSortBy] = useState("score");
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState("");
  const [toast, setToast] = useState("");
  const toastTimer = useRef(null);
  const resultsRef = useRef(null);

  const showToast = (message) => {
    setToast(message);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(""), 3000);
  };
  const clearErrors = () => { setErrors({}); setFormError(""); };

  // Start the search form from the skills / interests / level saved on the user's profile.
  useEffect(() => {
    if (!user) return;
    setLevel(user.experience_level); setSkills(user.skills); setInterests(user.interests);
  }, [user]);
  useEffect(() => {
    api("/api/health").then(setHealth).catch((err) => setHealthError(err.message));
  }, []);
  useEffect(() => { if (data && resultsRef.current) resultsRef.current.scrollIntoView({ behavior: "smooth" }); }, [data]);

  async function submit(event) {
    event.preventDefault();
    clearErrors();
    const finalSkills = addChip(skills, skillDraft, 10, showToast);
    const finalInterests = addChip(interests, interestDraft, 5, showToast);
    setSkills(finalSkills); setSkillDraft(""); setInterests(finalInterests); setInterestDraft("");

    const payload = { experience_level: level, skills: finalSkills, interests: finalInterests, use_ai_summary: useAi };
    const found = {};                                  // quick client-side checks (the server validates again)
    if (payload.skills.length === 0) found.skills = "Add at least one skill";
    if (Object.keys(found).length) { setErrors(found); return; }

    setLoading(true);
    try {
      const result = await api("/api/recommendations", { method: "POST", body: JSON.stringify(payload) });
      setData(result); setDifficulty("all"); setSortBy("score");
    } catch (err) {
      if (err.status === 401) { window.location.assign("/login?next=/"); return; }       // login expired
      setErrors(err.fieldErrors || {});
      setFormError(err.message);
    } finally {
      setLoading(false);
    }
  }

  const list = data ? data.recommendations.filter((r) => difficulty === "all" || r.difficulty === difficulty) : [];
  if (sortBy === "stars") list.sort((a, b) => b.repo_stars - a.repo_stars);
  else if (sortBy === "recent") list.sort((a, b) => a.days_since_update - b.days_since_update);
  else list.sort((a, b) => b.match_score - a.match_score);

  const field = (key) => (errors[key] ? " invalid" : "");

  return (
    <>
      <Header homeLinks />

      <main>
        <section className="hero" id="find">
          <div className="container hero-grid">
            <div className="hero-text">
              <p className="eyebrow">AI-assisted open-source discovery</p>
              <h1>Find your next open‑source <em>contribution.</em></h1>
              <p className="lead">Tell RepoLens what you know and what you like. It searches live GitHub repositories, scores every open issue against your profile and shows what you should learn to solve it.</p>
              <div className="hero-links"><a className="btn btn-primary" href="/discover">Explore discovery →</a><a className="btn btn-outline" href="/repositories">Explore repositories</a></div>
              <p className="status-line" id="status-line" aria-live="polite">
                {healthError ? <><span className="dot bad" />{healthError}</>
                  : !health ? "Checking server..."
                  : <>
                      <span className={"dot " + (health.database === "connected" ? "ok" : "bad")} />
                      {health.database === "connected" ? "Server online, MongoDB connected" : "Server online, but MongoDB is not reachable - start MongoDB first"}
                      {!health.github_token_configured && " · No GitHub token set (limited requests per hour)"}
                    </>}
              </p>
            </div>

            {user === null ? (
              <div className="card form-card login-cta" id="login-cta">
                <h2>Create your free account</h2>
                <p className="muted">Save your skills and experience once, then get personal recommendations and a dashboard with your past searches.</p>
                <a className="btn btn-primary btn-block" href="/register">Sign up</a>
                <p className="auth-switch muted">Already registered? <a href="/login?next=/">Log in</a></p>
              </div>
            ) : user === undefined ? <div className="card form-card"><p className="muted">Loading...</p></div> : (
            <form className="card form-card" id="profile-form" noValidate onSubmit={submit} onInput={clearErrors}>
              <h2>Search for {user.name.split(" ")[0]}</h2>
              <p className="muted small">Starts from your saved profile. Changes here apply to this search only - edit your <a href="/dashboard#profile">profile</a> to save them.</p>

              <div className={"field" + field("experience_level")}>
                <label htmlFor="level">Experience level</label>
                <select id="level" name="experience_level" value={level} onChange={(e) => setLevel(e.target.value)}>
                  <option value="beginner">Beginner - learning, few projects</option>
                  <option value="intermediate">Intermediate - built several projects</option>
                  <option value="advanced">Advanced - comfortable with large codebases</option>
                </select>
                <span className="field-error" data-error-for="experience_level">{errors.experience_level || ""}</span>
              </div>

              <div className={"field" + field("skills")}>
                <label htmlFor="skills-input">Programming skills <small>(press Enter or comma to add, max 10)</small></label>
                <ChipInput boxId="skills-chips" inputId="skills-input" listId="skill-suggestions" placeholder="e.g. Python, JavaScript, Django"
                  values={skills} draft={skillDraft} max={10} onValues={(v) => { setSkills(v); clearErrors(); }} onDraft={setSkillDraft} onLimit={showToast} options={SKILL_OPTIONS} />
                <span className="field-error" data-error-for="skills">{errors.skills || ""}</span>
              </div>

              <div className={"field" + field("interests")}>
                <label htmlFor="interests-input">Interests <small>(optional, max 5)</small></label>
                <ChipInput boxId="interests-chips" inputId="interests-input" listId="interest-suggestions" placeholder="e.g. web development"
                  values={interests} draft={interestDraft} max={5} onValues={(v) => { setInterests(v); clearErrors(); }} onDraft={setInterestDraft} onLimit={showToast} options={INTEREST_OPTIONS} />
                <span className="field-error" data-error-for="interests">{errors.interests || ""}</span>
              </div>

              {health && health.llm_enabled && (
                <label className="check" id="ai-option">
                  <input type="checkbox" id="use-ai" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> Add short AI explanations for the top 3 results (optional LLM)
                </label>
              )}

              {formError && <div className="banner banner-error" id="form-error" role="alert">{formError}</div>}
              <button className="btn btn-primary btn-block" id="submit-btn" type="submit" disabled={loading}>
                {loading ? <><span className="spinner" /> Searching GitHub... (5-20 seconds)</> : "Find my issues"}
              </button>
            </form>
            )}
          </div>
        </section>

        {data && (
          <section className="results" id="results" ref={resultsRef}>
            <div className="container">
              <div className="results-head">
                <div>
                  <h2>Recommended for you</h2>
                  <p className="muted" id="results-summary">
                    {`${data.meta.returned} issues ranked from ${data.meta.issues_considered} open issues in ${data.meta.repos_searched} repositories`}
                    {data.meta.cache_hits ? ` (${data.meta.cache_hits} GitHub responses served from cache)` : ""}
                    {data.meta.semantic_used ? " · ranked with TF-IDF and sentence embeddings" : ""}
                  </p>
                </div>
                <div className="toolbar">
                  <label>Difficulty
                    <select id="filter-difficulty" value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
                      <option value="all">All</option><option>Beginner</option><option>Intermediate</option><option>Advanced</option>
                    </select>
                  </label>
                  <label>Sort by
                    <select id="sort-by" value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
                      <option value="score">Best match</option><option value="stars">Most stars</option><option value="recent">Recently updated</option>
                    </select>
                  </label>
                </div>
              </div>
              <div id="cards" className="cards">
                {list.map((rec) => <IssueCard key={rec.issue_url} rec={rec} profileId={data.profile_id} runId={data.run_id} onToast={showToast} />)}
                {data.recommendations.length > 0 && list.length === 0 && <p className="muted">No results for this difficulty. Try another filter.</p>}
              </div>
              {data.message && <p className="muted" id="empty-note">{data.message}</p>}
            </div>
          </section>
        )}

        <section className="container mode-showcase"><p className="eyebrow">Your discovery toolkit</p><h2>Two ways to find the right issue.</h2><div className="mode-cards"><article className="card"><span className="mode-label">01 / QUICK SEARCH</span><h3>Semantic discovery</h3><p className="muted">Match open issues to your skills and interests, with transparent ranking and learning suggestions.</p><a href="/discover">Open discovery →</a></article><article className="card deep-card"><span className="mode-label">02 / DEEP SEARCH</span><h3>Agentic investigation</h3><p className="muted">Investigate repositories and issues with AI agents, inspect evidence and plan your contribution.</p><a href="/agent">Launch agent →</a></article></div></section>
        <section className="how" id="how">
          <div className="container">
            <h2>How RepoLens works</h2>
            <div className="steps">
              <div className="step"><span className="step-num">1</span><h3>Describe yourself</h3><p>Create an account and save your skills, interests and experience. Input is validated and stored in MongoDB.</p></div>
              <div className="step"><span className="step-num">2</span><h3>Search GitHub</h3><p>The Node.js/Express gateway forwards the request to the Python engine, which finds active repositories with beginner-friendly issues using the GitHub REST API.</p></div>
              <div className="step"><span className="step-num">3</span><h3>Score and rank</h3><p>A rule-based engine combined with scikit-learn TF-IDF similarity scores each issue on skills, interests, difficulty fit, project health and quality.</p></div>
              <div className="step"><span className="step-num">4</span><h3>Pick and learn</h3><p>Open the issue on GitHub, see which skills to learn first, and tell us how useful the result was.</p></div>
            </div>
          </div>
        </section>

        {user && <FeedbackSection data={data} />}
      </main>

      <footer className="site-footer">
        <div className="container">RepoLens 2.0 · Discover, understand and contribute to open source.</div>
      </footer>

      <div className={"toast" + (toast ? "" : " hidden")} id="toast" role="status">{toast}</div>
    </>
  );
}

function FeedbackSection({ data }) {
  const [rating, setRating] = useState("");
  const [comment, setComment] = useState("");
  const [message, setMessage] = useState(null);       // { text, error }

  async function submit(event) {
    event.preventDefault();
    setMessage(null);
    if (!rating && !comment.trim()) { setMessage({ text: "Please choose a rating or write a comment.", error: true }); return; }
    try {
      const res = await api("/api/feedback", {
        method: "POST",
        body: JSON.stringify({ profile_id: data ? data.profile_id : null, run_id: data ? data.run_id : null, rating: rating ? Number(rating) : null, comment: comment.trim() }),
      });
      setMessage({ text: res.message, error: false });
      setRating(""); setComment("");
    } catch (err) {
      setMessage({ text: Object.values(err.fieldErrors || {})[0] || err.message, error: true });
    }
  }

  return (
    <section className="feedback" id="feedback">
      <div className="container narrow">
        <h2>Share your feedback</h2>
        <p className="muted">Help us improve the recommendations. You can also use the thumbs up/down on each result.</p>
        <form className="card" id="feedback-form" noValidate onSubmit={submit}>
          <div className="field">
            <label htmlFor="fb-rating">Overall rating</label>
            <select id="fb-rating" value={rating} onChange={(e) => setRating(e.target.value)}>
              <option value="">Select...</option>
              <option value="5">5 - Excellent</option><option value="4">4 - Good</option><option value="3">3 - Okay</option>
              <option value="2">2 - Poor</option><option value="1">1 - Very poor</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="fb-comment">Comment <small>(max 500 characters)</small></label>
            <textarea id="fb-comment" rows={3} maxLength={500} placeholder="What worked? What should be better?" value={comment} onChange={(e) => setComment(e.target.value)} />
          </div>
          {message && <div className={"banner" + (message.error ? " banner-error" : "")} id="fb-message" role="status">{message.text}</div>}
          <button className="btn btn-primary" type="submit">Send feedback</button>
        </form>
      </div>
    </section>
  );
}

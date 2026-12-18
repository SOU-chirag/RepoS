/* RepoLens main page logic: form -> POST /api/recommendations -> render cards -> feedback */

const state = { results: [], runId: null, profileId: null };
const $ = (id) => document.getElementById(id);

/* ---------- chip inputs (skills / interests) ---------- */
function setupChips(containerId, inputId, max) {
  const box = $(containerId);
  const input = $(inputId);
  const values = [];

  function render() {
    box.querySelectorAll(".chip").forEach((c) => c.remove());
    clearErrors();                       // the user is editing -> old error messages are no longer true
    values.forEach((value, index) => {
      const chip = el("span", { class: "chip" }, value,
        el("button", { type: "button", "aria-label": "Remove " + value, text: "×", onclick: () => { values.splice(index, 1); render(); } }));
      box.insertBefore(chip, input);
    });
  }
  function add(raw) {
    const v = raw.trim().replace(/,+$/, "").trim();
    if (!v) return;
    if (values.length >= max) { showToast(`You can add at most ${max} items`); return; }
    if (!values.some((x) => x.toLowerCase() === v.toLowerCase())) values.push(v);
    render();
  }
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(input.value); input.value = ""; }
    else if (e.key === "Backspace" && !input.value && values.length) { values.pop(); render(); }
  });
  input.addEventListener("blur", () => { add(input.value); input.value = ""; });
  input.addEventListener("change", () => { add(input.value); input.value = ""; });
  box.addEventListener("click", () => input.focus());
  return { get: () => [...values], commit: () => { add(input.value); input.value = ""; } };
}

const skillsBox = setupChips("skills-chips", "skills-input", 10);
const interestsBox = setupChips("interests-chips", "interests-input", 5);

/* ---------- form errors ---------- */
function clearErrors() {
  document.querySelectorAll(".field-error").forEach((s) => (s.textContent = ""));
  document.querySelectorAll(".field.invalid").forEach((f) => f.classList.remove("invalid"));
  $("form-error").classList.add("hidden");
}
function showFieldError(field, message) {
  const span = document.querySelector(`[data-error-for="${field}"]`);
  if (!span) return false;
  span.textContent = message;
  span.closest(".field").classList.add("invalid");
  return true;
}
function showFormError(message) {
  const box = $("form-error");
  box.textContent = message;
  box.classList.remove("hidden");
}

$("profile-form").addEventListener("input", clearErrors);

/* ---------- server status ---------- */
async function loadHealth() {
  const line = $("status-line");
  try {
    const h = await api("/api/health");
    const dbOk = h.database === "connected";
    line.replaceChildren(el("span", { class: "dot " + (dbOk ? "ok" : "bad") }),
      dbOk ? "Server online, MongoDB connected" : "Server online, but MongoDB is not reachable - start MongoDB first");
    if (!h.github_token_configured) line.append(" · No GitHub token set (limited requests per hour)");
    if (h.llm_enabled) $("ai-option").classList.remove("hidden");
  } catch (err) {
    line.replaceChildren(el("span", { class: "dot bad" }), err.message);
  }
}

/* ---------- submit profile ---------- */
$("profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  clearErrors();
  skillsBox.commit(); interestsBox.commit();

  const payload = {
    name: $("name").value.trim(),
    experience_level: $("level").value,
    skills: skillsBox.get(),
    interests: interestsBox.get(),
    use_ai_summary: $("use-ai").checked,
  };

  // quick client-side checks (the server validates again)
  let ok = true;
  if (payload.name.length < 2) { showFieldError("name", "Please enter your name (at least 2 characters)"); ok = false; }
  if (payload.skills.length === 0) { showFieldError("skills", "Add at least one skill"); ok = false; }
  if (!ok) return;

  const button = $("submit-btn");
  button.disabled = true;
  button.replaceChildren(el("span", { class: "spinner" }), " Searching GitHub... (5-20 seconds)");
  try {
    const data = await api("/api/recommendations", { method: "POST", body: JSON.stringify(payload) });
    state.results = data.recommendations;
    state.runId = data.run_id;
    state.profileId = data.profile_id;
    renderResults(data);
    $("results").scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    let shown = false;
    for (const [field, message] of Object.entries(err.fieldErrors || {})) shown = showFieldError(field, message) || shown;
    showFormError(err.message);
  } finally {
    button.disabled = false;
    button.textContent = "Find my issues";
  }
});

/* ---------- results ---------- */
function renderResults(data) {
  $("results").classList.remove("hidden");
  const m = data.meta;
  $("results-summary").textContent =
    `${m.returned} issues ranked from ${m.issues_considered} open issues in ${m.repos_searched} repositories` +
    (m.cache_hits ? ` (${m.cache_hits} GitHub responses served from cache)` : "");
  $("filter-difficulty").value = "all";
  $("sort-by").value = "score";
  const note = $("empty-note");
  note.textContent = data.message || "";
  note.classList.toggle("hidden", !data.message);
  drawCards();
}

function drawCards() {
  const difficulty = $("filter-difficulty").value;
  const sortBy = $("sort-by").value;
  let list = state.results.filter((r) => difficulty === "all" || r.difficulty === difficulty);
  if (sortBy === "stars") list.sort((a, b) => b.repo_stars - a.repo_stars);
  else if (sortBy === "recent") list.sort((a, b) => a.days_since_update - b.days_since_update);
  else list.sort((a, b) => b.match_score - a.match_score);

  const container = $("cards");
  container.replaceChildren(...list.map(buildCard));
  if (state.results.length && !list.length) container.append(el("p", { class: "muted", text: "No results for this difficulty. Try another filter." }));
}

const BREAKDOWN_LABELS = { skill_match: ["Skill match", 40], interest_match: ["Interest match", 20], difficulty_fit: ["Difficulty fit", 25], repo_health: ["Project health", 10], issue_quality: ["Issue quality", 5] };

function buildCard(rec) {
  const score = el("div", { class: "score", style: `--p:${rec.match_score}` }, el("span", { text: Math.round(rec.match_score) }));
  const scoreWrap = el("div", { class: "score-wrap" }, score, el("div", { class: "score-label", text: "match score" }));

  const bars = Object.entries(BREAKDOWN_LABELS).map(([key, [label, max]]) =>
    el("div", { class: "bar-row" }, el("span", { text: label }),
      el("div", { class: "bar" }, el("i", { style: `width:${(rec.score_breakdown[key] / max) * 100}%` })),
      el("span", { text: `${rec.score_breakdown[key]}/${max}` })));

  const fbRow = el("div", { class: "card-actions" });
  const sendFeedback = async (helpful) => {
    try {
      await api("/api/feedback", { method: "POST", body: JSON.stringify({ profile_id: state.profileId, run_id: state.runId, issue_url: rec.issue_url, helpful }) });
      fbRow.querySelectorAll("button.fb").forEach((b) => b.remove());
      fbRow.append(el("span", { class: "thanks", text: "Thanks for your feedback!" }));
    } catch (err) { showToast(err.message); }
  };
  fbRow.append(
    el("a", { class: "btn btn-primary btn-small", href: rec.issue_url, target: "_blank", rel: "noopener noreferrer", text: "Open on GitHub" }),
    el("button", { class: "btn btn-outline btn-small fb", type: "button", text: "👍 Helpful", onclick: () => sendFeedback(true) }),
    el("button", { class: "btn btn-outline btn-small fb", type: "button", text: "👎 Not helpful", onclick: () => sendFeedback(false) }));

  const body = el("div", {},
    el("h3", { class: "issue-title" }, el("a", { href: rec.issue_url, target: "_blank", rel: "noopener noreferrer", text: rec.issue_title })),
    el("div", { class: "repo-line" },
      el("a", { href: rec.repo_url, target: "_blank", rel: "noopener noreferrer", text: rec.repo_full_name }),
      rec.repo_language ? el("span", { text: rec.repo_language }) : null,
      el("span", { text: `★ ${rec.repo_stars.toLocaleString()}` }),
      el("span", { text: `updated ${rec.days_since_update} day(s) ago` }),
      el("span", { class: "badge " + rec.difficulty, text: rec.difficulty })),
    rec.labels.length ? el("div", { class: "labels" }, rec.labels.slice(0, 6).map((l) => el("span", { class: "label", text: l }))) : null,
    el("ul", { class: "reasons" }, rec.reasons.map((r) => el("li", { text: r }))),
    rec.skills_to_learn.length ? el("div", { class: "learn" }, el("strong", { text: "Skills to learn:" }), rec.skills_to_learn.map((s) => el("span", { class: "chip", text: s }))) : null,
    rec.ai_summary ? el("div", { class: "ai-box" }, el("strong", { text: "AI note: " }), rec.ai_summary) : null,
    el("details", { class: "breakdown" }, el("summary", { text: "Score breakdown" }), bars),
    fbRow);

  return el("article", { class: "card issue" }, scoreWrap, body);
}

$("filter-difficulty").addEventListener("change", drawCards);
$("sort-by").addEventListener("change", drawCards);

/* ---------- general feedback form ---------- */
$("feedback-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const box = $("fb-message");
  const rating = $("fb-rating").value;
  const comment = $("fb-comment").value.trim();
  box.className = "banner hidden";
  if (!rating && !comment) {
    box.textContent = "Please choose a rating or write a comment.";
    box.className = "banner banner-error";
    return;
  }
  try {
    const data = await api("/api/feedback", {
      method: "POST",
      body: JSON.stringify({ profile_id: state.profileId, run_id: state.runId, rating: rating ? Number(rating) : null, comment }),
    });
    box.textContent = data.message;
    box.className = "banner";
    $("feedback-form").reset();
  } catch (err) {
    box.textContent = Object.values(err.fieldErrors || {})[0] || err.message;
    box.className = "banner banner-error";
  }
});

loadHealth();

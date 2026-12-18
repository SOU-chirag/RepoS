/* RepoLens admin dashboard. The admin key is kept in sessionStorage (cleared when the tab closes). */
const $ = (id) => document.getElementById(id);
const adminHeaders = () => ({ "X-Admin-Key": sessionStorage.getItem("repolensAdminKey") || "" });

function fmtDate(iso) { return new Date(iso).toLocaleString(); }

function makeTable(table, headers, rows, emptyText) {
  table.replaceChildren(el("thead", {}, el("tr", {}, headers.map((h) => el("th", { text: h })))));
  const body = el("tbody");
  if (!rows.length) body.append(el("tr", {}, el("td", { colspan: String(headers.length), class: "muted", text: emptyText })));
  rows.forEach((cells) => body.append(el("tr", {}, cells.map((c) => el("td", {}, c)))));
  table.append(body);
}

function drawBars(container, items, labelKey) {
  const max = Math.max(1, ...items.map((i) => i.count));
  if (!items.length) { container.replaceChildren(el("p", { class: "muted", text: "No data yet." })); return; }
  container.replaceChildren(...items.map((i) =>
    el("div", { class: "bar-row" }, el("span", { text: i[labelKey] }),
      el("div", { class: "bar" }, el("i", { style: `width:${(i.count / max) * 100}%` })), el("span", { text: i.count }))));
}

async function loadDashboard() {
  const [stats, runs, feedback] = await Promise.all([
    api("/api/admin/stats", { headers: adminHeaders() }),
    api("/api/admin/runs", { headers: adminHeaders() }),
    api("/api/admin/feedback", { headers: adminHeaders() }),
  ]);

  const helpfulTotal = stats.helpful_yes + stats.helpful_no;
  const cards = [
    [stats.total_profiles, "Profiles submitted"], [stats.total_runs, "Recommendation runs"],
    [stats.total_feedback, "Feedback entries"],
    [stats.average_rating === null ? "-" : stats.average_rating + " / 5", `Average rating (${stats.rated_count} ratings)`],
    [helpfulTotal ? Math.round((stats.helpful_yes / helpfulTotal) * 100) + "%" : "-", "Marked helpful"],
  ];
  $("stat-cards").replaceChildren(...cards.map(([v, l]) => el("div", { class: "stat" }, el("b", { text: v }), el("span", { text: l }))));
  drawBars($("top-skills"), stats.top_skills, "skill");
  drawBars($("levels"), stats.experience_levels, "level");

  makeTable($("runs-table"), ["When", "Name", "Level", "Skills", "Results"],
    runs.map((r) => [fmtDate(r.created_at), r.name, r.level, r.skills.join(", "), String(r.returned)]), "No searches yet.");
  makeTable($("feedback-table"), ["When", "Rating", "Helpful", "Comment", "Issue"],
    feedback.map((f) => [fmtDate(f.created_at), f.rating ? f.rating + "/5" : "-", f.helpful === true ? "Yes" : f.helpful === false ? "No" : "-",
      f.comment || "-", f.issue_url ? el("a", { href: f.issue_url, target: "_blank", rel: "noopener noreferrer", text: "view" }) : "-"]),
    "No feedback yet.");
}

async function showDashboard() {
  try {
    await loadDashboard();
    $("login-box").classList.add("hidden");
    $("dashboard").classList.remove("hidden");
    $("logout").classList.remove("hidden");
  } catch (err) {
    sessionStorage.removeItem("repolensAdminKey");
    $("dashboard").classList.add("hidden");
    $("login-box").classList.remove("hidden");
    const box = $("login-error");
    box.textContent = err.status === 401 ? "Wrong admin key." : err.message;
    box.classList.remove("hidden");
  }
}

$("login-form").addEventListener("submit", (e) => {
  e.preventDefault();
  $("login-error").classList.add("hidden");
  sessionStorage.setItem("repolensAdminKey", $("admin-key").value);
  showDashboard();
});
$("logout").addEventListener("click", (e) => {
  e.preventDefault();
  sessionStorage.removeItem("repolensAdminKey");
  location.reload();
});
if (sessionStorage.getItem("repolensAdminKey")) showDashboard();

// Shared view model; scores are engine-local, not calibrated against each other.
export function normalizeSemantic(rows = []) {
  return rows.map(r => ({url:r.issue_url,title:r.issue_title,difficulty:r.difficulty,score:r.match_score,skills:r.skills_to_learn || [],reasons:r.reasons || []}));
}
export function normalizeAgent(state = {}) {
  const rows = (state.shortlist || []).map(r => ({url:r.url,title:r.title,difficulty:r.difficulty,score:r.match_score,skills:r.skills_to_learn || [],reasons:r.reasons || []}));
  const issue = state.investigation?.issue;
  if (issue && !rows.some(r => r.url === issue.url)) rows.push({url:issue.url,title:issue.title,difficulty:state.plan?.difficulty || 'unknown',skills:[],reasons:[]});
  return rows.map(r => ({...r,selected:r.url === issue?.url}));
}
export function compareIssues(semantic, agent) {
  const key = r => r.url.replace(/\/$/, '').toLowerCase();
  const a = new Map(semantic.filter(r=>r.url).map(r=>[key(r),r]));
  const b = new Map(agent.filter(r=>r.url).map(r=>[key(r),r]));
  return [...new Set([...a.keys(),...b.keys()])].map(k=>({url:k,semantic:a.get(k),agent:b.get(k)}));
}

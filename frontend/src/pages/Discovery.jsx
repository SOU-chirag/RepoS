import {useEffect,useState} from 'react';
import {api} from '../api.js';
import {RequireLogin,useAuth} from '../auth.jsx';
import Header from '../components/Header.jsx';
import SaveIssue from '../components/SaveIssue.jsx';
import {Link,RunStatus,Stepper} from '../components/agent.jsx';
import {normalizeSemantic,normalizeAgent,compareIssues} from '../discovery.js';

export default function Discovery(){return <RequireLogin><DiscoveryInner/></RequireLogin>}
function DiscoveryInner(){
 const {user}=useAuth();
 const [mode,setMode]=useState('semantic'),[skills,setSkills]=useState((user.skills||[]).join(', ')),[interests,setInterests]=useState((user.interests||[]).join(', ')),[level,setLevel]=useState(user.experience_level||'beginner');
 const [goal,setGoal]=useState(''),[semantic,setSemantic]=useState(null),[agent,setAgent]=useState(null),[busy,setBusy]=useState(false),[errors,setErrors]=useState({}),[history,setHistory]=useState([]),[activeMode,setActiveMode]=useState('');
 const report=(key,e)=>setErrors(old=>({...old,[key]:e.message}));
 async function loadHistory(){
  const results=await Promise.allSettled([api('/api/dashboard'),api('/api/agent/runs')]);
  const rows=[];
  if(results[0].status==='fulfilled') rows.push(...results[0].value.recent_runs.map(r=>({id:r.run_id,title:r.top_title||'No matching issues',date:r.created_at,kind:'Semantic',href:`/runs/${r.run_id}`}))); else report('semantic history',results[0].reason);
  if(results[1].status==='fulfilled') rows.push(...results[1].value.runs.map(r=>({id:r.id,title:r.goal||'Contribution search',date:r.created_at,kind:'Agent',href:`/agent/${r.id}`}))); else report('agent history',results[1].reason);
  setHistory(rows.sort((a,b)=>new Date(b.date)-new Date(a.date)));
 }
 useEffect(()=>{loadHistory()},[]);
 const running=agent && ['queued','running'].includes(agent.status);
 useEffect(()=>{
  if(!running)return;
  let stopped=false,timer;
  async function poll(){try{const result=await api(`/api/agent/runs/${encodeURIComponent(agent.id)}`);if(stopped)return;setAgent(result.run);setErrors(old=>({...old,poll:''}));if(['queued','running'].includes(result.run.status))timer=setTimeout(poll,2000);else loadHistory();}catch(e){if(!stopped){report('poll',e);timer=setTimeout(poll,5000);}}}
  poll();return()=>{stopped=true;clearTimeout(timer)};
 },[agent?.id,running]);
 async function submit(e){
  e.preventDefault(); const tags=s=>[...new Set(s.split(',').map(x=>x.trim()).filter(Boolean))];
  const payload={skills:tags(skills),interests:tags(interests),experience_level:level};
  setErrors({});if(!payload.skills.length||payload.skills.length>10||payload.interests.length>5){report('form',new Error('Enter 1–10 skills and up to 5 interests.'));return;}
  setBusy(true);setSemantic(null);setAgent(null);setActiveMode(mode);
  const jobs=[];
  if(mode!=='agent')jobs.push(api('/api/recommendations',{method:'POST',body:JSON.stringify(payload)}).then(setSemantic).catch(e=>report('semantic',e)));
  if(mode!=='semantic')jobs.push(api('/api/agent/runs',{method:'POST',body:JSON.stringify({...payload,goal:goal.trim(),mode:'auto'})}).then(r=>setAgent(r.run)).catch(e=>report('agent',e)));
  await Promise.all(jobs);setBusy(false);loadHistory();
 }
 const a=normalizeSemantic(semantic?.recommendations),b=normalizeAgent(agent?.state),comparison=compareIssues(a,b);
 return <><Header/><main className="container repos-page discovery"><div className="discovery-intro"><p className="eyebrow">Open-source intelligence</p><h1>Discover your next contribution.</h1><p className="muted">Search broadly, investigate deeply, or compare both engines using the same skills and interests.</p></div>
 <form className="card discovery-console" onSubmit={submit}><fieldset disabled={busy||running}><legend>Discovery mode</legend><div className="discovery-modes">{[['semantic','Quick · Semantic Search'],['agent','Deep · Agentic AI'],['compare','Compare both']].map(([v,label])=><label key={v}><input type="radio" name="mode" checked={mode===v} onChange={()=>setMode(v)}/> {label}</label>)}</div>
 <div className="discovery-fields"><div className="field"><label htmlFor="ds">Skills (comma separated)</label><input id="ds" value={skills} onChange={e=>setSkills(e.target.value)} required/></div><div className="field"><label htmlFor="di">Interests (comma separated)</label><input id="di" value={interests} onChange={e=>setInterests(e.target.value)}/></div>
 <div className="field"><label htmlFor="dl">Experience</label><select id="dl" value={level} onChange={e=>setLevel(e.target.value)}>{['beginner','intermediate','advanced'].map(x=><option key={x}>{x}</option>)}</select></div></div>
 {mode!=='semantic'&&<div className="field"><label htmlFor="dg">Optional agent goal (agent only)</label><textarea id="dg" maxLength={300} value={goal} onChange={e=>setGoal(e.target.value)}/><p className="muted small">Compare uses identical profile inputs; leave the goal blank for a closer comparison. Agents run automatically and never modify GitHub.</p></div>}
 <button className="btn btn-primary" disabled={busy||running}>{busy?'Searching…':mode==='agent'?'Start deep search':mode==='compare'?'Compare engines':'Run quick search'}</button></fieldset></form>
 {Object.entries(errors).filter(([,v])=>v).map(([k,v])=><p key={k} role="alert" className="banner banner-error">{k}: {v}</p>)}
 {busy&&<p role="status">Waiting for discovery engines…</p>}
 <div className="discovery-workspace"><aside className="card discovery-context"><p className="eyebrow">Search workspace</p><h3>Profile signals</h3><p className="muted small">Current input · edit above to refine your search.</p><div className="signal-list">{skills.split(',').map(x=>x.trim()).filter(Boolean).map((x,i)=><span className="tag" key={i}>{x}</span>)}</div><p className="small">Experience: <strong>{level}</strong></p><p className="small">{activeMode ? `Last search: ${activeMode}` : 'Ready to search'}</p></aside><div className="discovery-grid">{semantic&&<section><h2>Semantic results ({a.length})</h2><p className="muted">{semantic.meta.semantic_used?'Embedding similarity used':'Keyword / rule-based fallback'} · <a href={`/runs/${semantic.run_id}`}>Full results and feedback</a></p><Cards rows={a}/></section>}
 {agent&&<section><h2>Agent results</h2><RunStatus run={agent}/><Stepper state={agent.state}/><p><a href={`/agent/${agent.id}`}>Full investigation, controls and evidence</a></p>{agent.error&&<p role="alert">{typeof agent.error==='string'?agent.error:agent.error.message||'Agent failed'}</p>}<Cards rows={b}/>{agent.state?.investigation&&<div className="card"><h3>Investigation evidence</h3><p>{agent.state.investigation.problem_summary}</p>{(agent.state.investigation.relevant_code||[]).map((c,i)=><p key={i}><code>{c.path}:{c.start_line}–{c.end_line}</code></p>)}</div>}<details className="card"><summary>Execution summary</summary>{(agent.state?.events||[]).map((e,i)=><p key={i}><strong>{e.agent}</strong> {e.message}</p>)}</details></section>}{!semantic&&!agent&&<section className="card discovery-empty"><h2>Ranked results</h2><p className="muted">{busy?'Searching for matching issues…':'Run a search to see live GitHub recommendations and investigation evidence here.'}</p></section>}</div></div>
 {activeMode==='compare'&&semantic&&agent&&<section className="card"><h2>Compare results</h2><p className="muted">{running?'Provisional comparison while the agent runs.':'Comparison of returned issues, not a measure of accuracy.'} Agent shortlist covers a narrower investigation; scores are not directly comparable.</p><p>Shared: {comparison.filter(r=>r.semantic&&r.agent).length} · Semantic only: {comparison.filter(r=>!r.agent).length} · Agent only: {comparison.filter(r=>!r.semantic).length}</p><div className="discovery-table"><table><thead><tr><th>Issue</th><th>Semantic</th><th>Agent</th></tr></thead><tbody>{comparison.map(r=><tr key={r.url}><td><Link href={r.url}>{(r.semantic||r.agent).title}</Link></td><td>{r.semantic?r.semantic.difficulty:'Not returned'}</td><td>{r.agent?r.agent.difficulty:'Not returned'}</td></tr>)}</tbody></table></div></section>}
 <section className="card"><h2>Search history</h2>{history.length===0&&<p>No recent searches.</p>}<ul>{history.map(r=><li key={`${r.kind}-${r.id}`}><a href={r.href}>{r.title}</a> · {r.kind} · {new Date(r.date).toLocaleString()}</li>)}</ul></section></main></>;
}
function Cards({rows}){return rows.length?rows.map(r=><article className="card" key={r.url}><h3><Link href={r.url}>{r.title}</Link></h3><p>{r.difficulty||'Unknown difficulty'} {r.score!=null?`· Match ${Math.round(r.score)}`:''} {r.selected?'· Investigated':''}</p>{r.reasons.map((x,i)=><p key={i}>{x}</p>)}{r.skills.length>0&&<p>Skills to learn: {r.skills.join(', ')}</p>}<SaveIssue issue={{issue_url:r.url,issue_title:r.title,skills_to_learn:r.skills,difficulty:r.difficulty}}/></article>):<p className="muted">No issues returned yet.</p>}

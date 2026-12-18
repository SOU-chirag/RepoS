import {useEffect,useState} from 'react';
import {api} from '../api.js';
import Header from '../components/Header.jsx';
import {RequireLogin} from '../auth.jsx';
const statuses=['saved','preparing','in_progress','submitted','merged','closed'];
export default function Contributions(){return <RequireLogin><Journal/></RequireLogin>}
function Journal(){
 const [items,setItems]=useState([]),[error,setError]=useState(''),[url,setUrl]=useState(''),[title,setTitle]=useState(''),[skills,setSkills]=useState('');
 async function load(){try{setItems((await api('/api/contributions')).items);}catch(e){setError(e.message);}}
 useEffect(()=>{load()},[]);
 async function add(e){e.preventDefault();setError('');try{await api('/api/contributions',{method:'POST',body:JSON.stringify({issue_url:url,title,skills:skills.split(',').map(s=>s.trim()).filter(Boolean)})});setUrl('');setTitle('');setSkills('');await load();}catch(e){setError(e.message);}}
 return <><Header/><main className="container"><h1>Contribution journey</h1><p role="alert">{error}</p><p>{items.length} tracked · {items.filter(i=>i.status==='merged').length} merged · {items.filter(i=>i.status==='submitted').length} submitted</p><form className="card" onSubmit={add}><h2>Bookmark an issue</h2><label>GitHub issue URL<input required value={url} onChange={e=>setUrl(e.target.value)}/></label><label>Title<input required value={title} onChange={e=>setTitle(e.target.value)}/></label><label>Required skills (comma separated)<input value={skills} onChange={e=>setSkills(e.target.value)}/></label><button className="btn btn-primary">Save</button></form>{items.map(i=><Entry key={i.issue_url} item={i} reload={load}/>)}</main></>;
}
function Entry({item,reload}){
 const [status,setStatus]=useState(item.status),[pr,setPr]=useState(item.pr_url),[plan,setPlan]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const query='?issue_url='+encodeURIComponent(item.issue_url);
 async function action(method){setBusy(true);setError('');try{if(method==='GET')setPlan(await api('/api/contributions/roadmap'+query));else{await api('/api/contributions/item'+query,{method,...(method==='PATCH'?{body:JSON.stringify({status,pr_url:pr})}:{})});await reload();}}catch(e){setError(e.message);}finally{setBusy(false);}}
 return <article className="card"><h2><a href={item.issue_url} target="_blank" rel="noreferrer">{item.title}</a></h2><label>Status <select value={status} onChange={e=>setStatus(e.target.value)}>{statuses.map(s=><option key={s}>{s}</option>)}</select></label><label>Pull request URL<input value={pr} onChange={e=>setPr(e.target.value)}/></label><div className="card-actions"><button disabled={busy} onClick={()=>action('PATCH')}>Update</button><button disabled={busy} onClick={()=>action('GET')}>Learning roadmap</button><button disabled={busy} onClick={()=>{if(window.confirm('Remove this bookmark and history?'))action('DELETE')}}>Remove</button></div><p role="alert">{error}</p>{plan&&<section><h3>Preparation: {plan.difficulty} · ~{plan.estimated_hours} hours</h3><p>Missing skills: {plan.missing_skills.join(', ')||'None identified'}</p><ol>{plan.steps.map((s,i)=><li key={i}>{s.task} — <a href={s.documentation} target="_blank" rel="noreferrer">Documentation</a></li>)}</ol><p>{plan.note}</p></section>}<details><summary>Contribution history</summary><ul>{(item.history||[]).map((h,i)=><li key={i}>{h.status} — {h.at}</li>)}</ul></details></article>;
}

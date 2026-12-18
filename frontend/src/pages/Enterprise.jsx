
import {useEffect,useState} from "react";
import Header from "../components/Header.jsx";
import {RequireLogin} from "../auth.jsx";
import {api} from "../api.js";

const modules = [["New organization", "", ["Organization name"], null], ["Employees", "employees", ["Account email (optional for list)", "", "Action |list|admin|developer|viewer|remove"], null], ["Repositories", "repos", ["Personal GitHub import ID (optional for list)", "", "Action |list|share|revoke"], null], ["Ask code", "ask", ["Question", "Shared repository ID"], null], ["Onboarding", "onboard", ["Role and experience", "Shared repository ID"], null], ["PR review", "review", ["Pull request number", "Shared repository ID"], null], ["Impact", "impact", ["Changed file path", "Shared repository ID"], null], ["Tasks", "tasks", ["Title or task ID (optional for list)", "Employee ID (optional for status/list)", "Action |list|create|reassign|open|in progress|done"], null], ["Knowledge", "kb", ["Content or search phrase (optional for list)", "Title (optional for list or search)", "Action |list|search|publish|delete"], null], ["DevOps", "devops", ["Deployment question or sanitized log", "Shared repository ID"], ["owner", "admin", "developer"]], ["Security", "security", ["Actor ID (optional)"], ["owner", "admin"]], ["Operations", "operations", [], ["owner", "admin"]]];
export default function Enterprise(){
  return <RequireLogin><Workspace/></RequireLogin>;
}
function Workspace(){
  const [teams,setTeams]=useState([]), [id,select]=useState("");
  const [tab,change]=useState(0), [result,show]=useState(null);
  const [error,fail]=useState(""), [busy,wait]=useState(false);
  const team=teams.find(t=>t.id===id);
  const [title,path,fields]=modules[tab];
  async function load(next){
    const rows=await api("/api/orgs");
    setTeams(rows); select(next || rows[0]?.id || "");
  }
  useEffect(()=>{load().catch(e=>fail(e.message))},[]);
  function reset(index){change(index);show(null);fail("")}
  async function send(e){
    e.preventDefault();wait(true);fail("");show(null);
    const data=Object.fromEntries(new FormData(e.currentTarget));
    try{
      const url="/api/orgs"+(tab?"/"+id+"/"+path:"");
      const reply=await api(url,{method:"POST",headers:{"X-RepoLens":"workspace","Content-Type":"application/json"},body:JSON.stringify(data)});
      if(!tab) await load(reply.id);
      show(reply);
    }catch(err){fail(err.message)}finally{wait(false)}
  }
  return <><Header/><main className="container dash">
    <p className="muted">REPOLENS / ENTERPRISE</p><h1>{team?.name || "Create your first workspace"}</h1>
    {team && <label>Organization <select disabled={busy} value={id} onChange={e=>{select(e.target.value); reset(0)}}>
      {teams.map(t=><option key={t.id} value={t.id}>{t.name} · {t.role}</option>)}</select></label>}
    {team && <div style={{marginTop:12,display:"flex",gap:10,flexWrap:"wrap"}}><a className="btn" href="/repositories">Import from GitHub</a>
    <button className="btn" disabled={busy} onClick={async()=>{wait(true);show(null);fail("");try{show(await api("/api/orgs/"+id+"/answers"))}catch(e){fail(e.message)}finally{wait(false)}}}>My AI history</button></div>}
    <nav style={{display:"flex",gap:8,flexWrap:"wrap",margin:"24px 0"}}>{modules.map(([name,,,roles],i)=>
      (!i || (team && (!roles || roles.includes(team.role)))) && <button key={name} disabled={busy} className={"btn "+(i===tab?"btn-primary":"")} onClick={()=>reset(i)}>{name}</button>)}</nav>
    <section className="card" style={{padding:24}}><h2>{title}</h2>
    {path==="repos" && <p>Copy the ID from My repositories. Sharing makes code available to every member for analysis. Syncing requires sharing again.</p>}
    {["ask","onboard","review","devops"].includes(path) && <p>Selected source or patch excerpts go to the configured AI provider. Remove secrets first. Review output before acting.</p>}
    {path==="employees" && <p>Verify the employee account before granting access. Roles apply immediately.</p>}
    <form key={id+tab} onSubmit={send} style={{display:"grid",gap:14,maxWidth:740}}>
      {fields.map((label,i)=>{if(!label)return null;const props={name:["value","target","option"][i],required:!label.includes("optional"),style:{display:"block",width:"100%",padding:12,borderRadius:8,border:"1px solid #8995ab",background:"transparent",color:"inherit"}};
        return <label key={label}>{label}{label.includes("|")?<select {...props}>{label.split("|").slice(1).map(x=><option key={x}>{x}</option>)}</select>:i===0 && tab?<textarea {...props} rows={4}/>:<input {...props}/>}</label>})}
      <button disabled={busy} className="btn btn-primary">{busy?"Working…":tab?"Run "+title:"Create organization"}</button></form>
    {error && <p role="alert" className="banner banner-error">{error}</p>}
    {result && <div aria-live="polite" style={{marginTop:24,overflowWrap:"anywhere"}}>{(Array.isArray(result)?result:[result]).map((row,i)=><article key={i} style={{borderTop:"1px solid #8995ab55",padding:"12px 0"}}>{Object.entries(row).map(([k,v])=><p key={k} style={{whiteSpace:"pre-wrap"}}><strong>{k} </strong>{Array.isArray(v)?v.join(", "):String(v)}</p>)}</article>)}{result.length===0 && "No records yet."}</div>}
    </section></main></>;
}

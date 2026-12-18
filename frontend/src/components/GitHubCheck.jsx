import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";

export default function GitHubCheck({token, connected, onPick}) {
  const [data,setData]=useState(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const serial=useRef(0);
  useEffect(()=>{
    serial.current++;
    setBusy(false);setError("");setData(null);
  },[token,connected]);
  async function check(){
    const id=++serial.current;
    setBusy(true);setData(null);setError("");
    try{
      const result=await api("/api/repositories/github/check",{
        method:"POST",body:JSON.stringify({token:token.trim() || null})
      });
      if(id===serial.current)setData(result);
    }catch(e){
      if(id===serial.current)setError(e.fieldErrors?.token || e.message);
    }finally{
      if(id===serial.current)setBusy(false);
    }
  }
  return <div>
    <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noreferrer">Create a fine-grained token on GitHub</a>
    <p><button type="button" className="btn btn-outline btn-small" onClick={check} disabled={busy || (!connected && !token.trim())}>{busy?"Checking…":"Check GitHub access"}</button></p>
    {error && <p role="alert" className="banner banner-error">{error}</p>}
    {data && <div role="status">
      <p>Signed in as <strong>@{data.login}</strong>. This check does not test writes.</p>
      {!data.repositories.length ? <p>No repositories visible. Check the token's repository selection.</p> :
      <label>Choose from up to 100 recent repositories
        <select defaultValue="" onChange={e=>{if(e.target.value)onPick(e.target.value);e.target.value="";}}>
          <option value="">Choose a repository</option>
          {data.repositories.map(r=><option key={r.name} value={r.name}>{r.name}{r.writable?"":" · no push permission reported"}</option>)}
        </select>
      </label>}
    </div>}
  </div>;
}

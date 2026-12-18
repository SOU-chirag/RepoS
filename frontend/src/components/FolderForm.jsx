import {useState} from "react";
import {selectFiles,pack} from "../folder.js";

function upload(form,progress){
  return new Promise((resolve,reject)=>{
    const req=new XMLHttpRequest();
    req.open("POST","/api/repositories/upload");
    req.responseType="json";
    req.upload.onprogress=e=>{if(e.lengthComputable) progress(Math.round(100*e.loaded/e.total));};
    req.onerror=()=>reject(Error("Upload interrupted. Check your connection."));
    req.onload=()=>{
      if(req.status===202 && req.response?.repository) resolve(req.response.repository);
      else reject(Error(req.response?.detail || "Upload failed. Check the folder and sign in again."));
    };
    req.send(form);
  });
}

export default function FolderForm({limits, githubBox}){
  const [selection,setSelection]=useState(null);
  const [name,setName]=useState("");
  const [error,setError]=useState("");
  const [status,setStatus]=useState("");
  const [progress,setProgress]=useState(0);
  function choose(e){
    setError(""); setSelection(null);
    try {
      const s=selectFiles(Array.from(e.target.files),limits || {});
      if(!s.entries.length) throw Error("No eligible files in this folder.");
      setSelection(s); setName(s.root.slice(0,80));
    }catch(err){setError(err.message);}
  }
  function omit(path){
    const entries=selection.entries.filter(x=>x.path!==path);
    const bytes=entries.reduce((sum,x)=>sum+76+2*x.name.length+x.file.size,22);
    setSelection({...selection,entries,bytes,excluded:[...selection.excluded,path]});
    setError("");
  }
  async function submit(e){
    e.preventDefault();
    if(!selection?.entries.length || status || !name.trim()) return;
    setError(""); setStatus("Preparing files"); setProgress(0);
    try{
      const archive=await pack(selection.entries,n=>setProgress(Math.round(100*n/selection.entries.length)));
      const form=new FormData();
      form.append("file",archive,"project.zip"); form.append("name",name.trim());
      setStatus("Uploading to RepoLens"); setProgress(0);
      const repo=await upload(form,setProgress);
      window.location.assign("/repositories/"+encodeURIComponent(repo.id)+"?folder=1");
    }catch(err){setStatus("");setError(err.message);}
  }
  return <form onSubmit={submit}>
    <p>Choose a project folder, review its files, then confirm the GitHub destination on the next screen.</p>
    {githubBox}
    <div className="field"><label htmlFor="folder-picker">Project folder · up to {limits?.max_upload_mb ?? 50} MB</label>
      <input id="folder-picker" type="file" webkitdirectory="" multiple disabled={!!status} onChange={choose}/></div>
    {selection && <>
      <div className="field"><label htmlFor="folder-name">Project name</label>
      <input id="folder-name" type="text" required maxLength={80} disabled={!!status} value={name} onChange={e=>setName(e.target.value)}/></div>
      <details><summary>{selection.entries.length} included · {(selection.bytes/1048576).toFixed(2)} MB</summary>
        <div className="folder-review">{selection.entries.map(x=>
          <div key={x.path}><code>{x.path}</code><button type="button" className="link-button" disabled={!!status} onClick={()=>omit(x.path)}>Exclude</button></div>
        )}</div></details>
      <details><summary>{selection.excluded.length} excluded locally</summary>
        <pre style={{maxHeight:150,overflow:"auto"}}>{selection.excluded.join("\n")}</pre></details>
      <p className="muted small">Common secret filenames, dependencies and Git metadata are skipped. Review other files for secrets. Custom .gitignore rules are not applied.</p>
      {selection.entries.length>(limits?.max_push_files ?? 500) && <p className="banner">This exceeds the GitHub push limit of {limits?.max_push_files ?? 500} changed files. Choose a smaller folder for a new repository.</p>}
      {status && <p role="status">{status} · {progress}% <progress max="100" value={progress}/></p>}
      <button className="btn btn-primary" disabled={!!status || !name.trim() || !selection.entries.length}>Upload and review GitHub push</button>
    </>}
    {error && <p className="banner banner-error" role="alert">{error}</p>}
  </form>;
}


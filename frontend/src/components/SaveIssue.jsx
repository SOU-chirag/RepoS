import { useState } from 'react';
import { api } from '../api.js';
import { useAuth } from '../auth.jsx';
export default function SaveIssue({issue}) {
 const {user}=useAuth(); const [message,setMessage]=useState(''); const [busy,setBusy]=useState(false);
 if(!user || !/^https:\/\/github\.com\/[^/]+\/[^/]+\/issues\/\d+\/?$/.test(issue.issue_url || '')) return null;
 async function save(){setBusy(true);try{await api('/api/contributions',{method:'POST',body:JSON.stringify({issue_url:issue.issue_url,title:issue.issue_title,skills:issue.skills_to_learn||[],difficulty:issue.difficulty||'unknown'})});setMessage('Saved');}catch(e){setMessage(e.message);}finally{setBusy(false);}}
 return <><button type="button" className="btn btn-outline btn-small" disabled={busy} onClick={save}>Save issue</button><span role="status">{message}</span></>;
}

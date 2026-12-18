const ignore = /^(?:\.git|node_modules|venv|\.venv|__pycache__|__macosx|\.tox|\.mypy_cache|\.pytest_cache|\.idea|\.gradle|\.aws|\.ssh|\.gnupg|\.kube|\.terraform|\.git-credentials|\.npmrc|\.pypirc|\.netrc|\.ds_store|thumbs\.db|\.env(?:\..*)?|id_(?:rsa|dsa|ecdsa|ed25519)|credentials(?:\.json)?|service[-_]?account.*\.json|secrets?\.json|.*\.(?:pem|key|p12|pfx|jks|keystore|ppk|tfstate|sqlite3?|db|pyc))$/i;
export function selectFiles(files, limits = {}) {
  const entries = [], excluded = [], seen = new Set();
  const root = files[0]?.webkitRelativePath.split("/")[0];
  let bytes = 22;
  for (const file of files) {
    const [folder, ...parts] = file.webkitRelativePath.split("/");
    const path = parts.join("/");
    if (!folder || folder !== root || !parts.length || parts.some(p => !p || p === "." || p === ".." || /[\\:\x00-\x1f]/.test(p))) throw Error("Select a single project folder with valid paths.");
    if (parts.some(p => ignore.test(p))) { excluded.push(path); continue; }
    if (file.size > (limits.max_file_mb ?? 25)*1048576) throw Error(path+" exceeds the individual file limit.");
    if (seen.has(path.toLowerCase())) throw Error("Duplicate path: "+path);
    seen.add(path.toLowerCase());
    const name = new TextEncoder().encode("project/"+path);
    if (name.length > 1024) throw Error("Path too long: "+path);
    bytes += 76 + 2*name.length + file.size;
    entries.push({file, path, name});
  }
  if (entries.length > Math.min(limits.max_archive_files ?? 20000,65534)) throw Error("Too many files. Select a smaller folder.");
  if (bytes > Math.min(limits.max_upload_mb ?? 50,limits.max_unpacked_mb ?? 200,4000)*1048576) throw Error("Folder exceeds the upload limit. Select a smaller folder.");
  return {root,entries,excluded,bytes};
}

// ZIP32 stored entries. A fixed wrapper preserves even a single nested source directory.
const table = Uint32Array.from({length:256},(_,n)=>{
  for(let k=0;k<8;k++) n=(n>>>1)^((n&1)?0xedb88320:0);
  return n;
});
function record(length, signature, fields){
  const view = new DataView(new ArrayBuffer(length));
  view.setUint32(0,signature,true);
  for(const [offset,value,width] of fields){
    if(width===4) view.setUint32(offset,value,true);
    else view.setUint16(offset,value,true);
  }
  return view.buffer;
}
export async function pack(entries,progress){
  const local=[],central=[];
  let offset=0, directorySize=0;
  for(const {file,name} of entries){
    const data=new Uint8Array(await file.arrayBuffer());
    if(data.length!==file.size) throw Error("A file changed. Select the folder again.");
    let crc=0xffffffff;
    for(const b of data) crc=(crc>>>8)^table[(crc^b)&255];
    const fields=[[4,20],[6,2048],[12,33],[14,~crc,4],[18,data.length,4],[22,data.length,4],[26,name.length]];
    local.push(record(30,0x04034b50,fields),name,data);
    central.push(record(46,0x02014b50,[[4,20],...fields.map(([p,v,w])=>[p+2,v,w]),[42,offset,4]]),name);
    offset+=30+name.length+data.length;
    directorySize+=46+name.length;
    progress(central.length/2);
  }
  const end=record(22,0x06054b50,[[8,entries.length],[10,entries.length],[12,directorySize,4],[16,offset,4]]);
  return new Blob([...local,...central,end],{type:"application/zip"});
}

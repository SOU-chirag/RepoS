import assert from "node:assert/strict";
import {writeFile} from "node:fs/promises";
import {selectFiles,pack} from "./src/folder.js";
function file(path,text="hello"){
  return Object.assign(new Blob([text]),{webkitRelativePath:"demo/"+path});
}
const s=selectFiles(["src/main.py","src/nested/ગુજરાતી.txt",".env",".env.local","nested/id_rsa","cert.pem",".git/config","venv/test","node_modules/a","app/credentials.json"].map(x=>file(x)));
assert.equal(s.entries.length,2);
assert.equal(s.excluded.length,8);
assert.throws(()=>selectFiles([file("../unsafe")]));
assert.throws(()=>selectFiles([file("A"),file("a")]));
assert.throws(()=>selectFiles([file("big")],{max_file_mb:0}));
const result=await pack(s.entries,()=>{});
assert.equal(result.size,s.bytes);
if(process.argv[2]) await writeFile(process.argv[2],Buffer.from(await result.arrayBuffer()));
console.log("Folder selection and ZIP size checks passed");

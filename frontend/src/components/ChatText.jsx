import { Fragment } from "react";

/* A tiny, safe renderer for the assistant's text: **bold**, `code`, - bullets, numbered lines and ``` fences.
   It builds React elements only (never HTML strings), so nothing the model or a repository file says can inject markup. */
function inline(text, keyBase) {
  const parts = [];
  const re = /(`[^`\n]+`|\*\*[^*\n]+\*\*)/g;
  let last = 0, m, i = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const tok = m[0];
    parts.push(tok.startsWith("`") ? <code key={`${keyBase}-${i++}`}>{tok.slice(1, -1)}</code> : <strong key={`${keyBase}-${i++}`}>{tok.slice(2, -2)}</strong>);
    last = m.index + tok.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

export default function ChatText({ text }) {
  const blocks = [];
  const lines = String(text || "").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      const code = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) { code.push(lines[i]); i += 1; }
      i += 1;
      blocks.push(<pre key={blocks.length} className="chat-code"><code>{code.join("\n")}</code></pre>);
    } else if (/^\s*[-*] /.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*] /.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*] /, "")); i += 1; }
      blocks.push(<ul key={blocks.length}>{items.map((t, k) => <li key={k}>{inline(t, `${blocks.length}-${k}`)}</li>)}</ul>);
    } else if (line.trim() === "") {
      i += 1;
    } else {
      blocks.push(<p key={blocks.length}>{inline(line, String(blocks.length))}</p>);
      i += 1;
    }
  }
  return <Fragment>{blocks}</Fragment>;
}

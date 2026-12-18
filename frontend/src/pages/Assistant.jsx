import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import ChatText from "../components/ChatText.jsx";
import Header from "../components/Header.jsx";
import { RequireLogin } from "../auth.jsx";

/* /repositories/<id>/assistant - chat with the code of ONE repository. Every answer shows the code it was based on. */
export default function Assistant() {
  return <RequireLogin><AssistantInner /></RequireLogin>;
}

const FEEDBACK = { up: "Marked helpful", down: "Marked not helpful" };

function Refs({ refs }) {
  if (!refs.length) return null;
  return (
    <div className="chat-refs" aria-label="Files this answer is based on">
      <span className="muted">Based on:</span>
      {refs.map((r) => (
        <code key={r.n} className="chat-ref" title={r.name || r.kind}>[{r.n}] {r.path}:{r.start_line}{r.end_line > r.start_line ? `-${r.end_line}` : ""}</code>
      ))}
    </div>
  );
}

function Findings({ findings }) {
  if (!findings.length) return null;
  return (
    <details className="chat-extra">
      <summary>{findings.length} finding{findings.length === 1 ? "" : "s"} with file and line</summary>
      <div className="table-wrap"><table>
        <thead><tr><th>Severity</th><th>Problem</th><th>Where</th></tr></thead>
        <tbody>{findings.map((f) => (
          <tr key={f.id}><td><span className={`sev sev-${f.severity}`}>{f.severity}</span></td><td>{f.title}<div className="muted">{f.suggestion}</div></td><td><code>{f.path}{f.line ? `:${f.line}` : ""}</code></td></tr>
        ))}</tbody>
      </table></div>
    </details>
  );
}

function Tasks({ tasks }) {
  const [copied, setCopied] = useState(false);
  if (!tasks.length) return null;
  const markdown = tasks.map((t) => `- [ ] ${t.title} (${t.priority}, effort ${t.effort})\n  - ${t.description}${t.files.length ? `\n  - Files: ${t.files.join(", ")}` : ""}\n  - Done when: ${t.acceptance}`).join("\n");
  async function copy() {
    try { await navigator.clipboard.writeText(markdown); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch (err) { /* clipboard blocked */ }
  }
  return (
    <details className="chat-extra" open>
      <summary>{tasks.length} development task{tasks.length === 1 ? "" : "s"}</summary>
      <ol className="chat-tasks">{tasks.map((t, i) => (
        <li key={i}><strong>{t.title}</strong> <span className={`sev sev-${t.priority}`}>{t.priority}</span> <span className="muted">effort {t.effort}</span>
          <div>{t.description}</div>{t.files.length > 0 && <div className="muted">Files: {t.files.map((f) => <code key={f}>{f}</code>)}</div>}
          <div className="muted">Done when: {t.acceptance}</div></li>
      ))}</ol>
      <button type="button" className="btn btn-outline btn-small" onClick={copy}>{copied ? "Copied" : "Copy as checklist"}</button>
    </details>
  );
}

function Feedback({ conversationId, message, onChange }) {
  const [busy, setBusy] = useState(false);
  const [comment, setComment] = useState("");
  const [asking, setAsking] = useState(false);
  const current = message.feedback && message.feedback.rating;

  async function send(rating, text = "") {
    setBusy(true);
    try {
      const res = await api(`/api/assistant/conversations/${conversationId}/messages/${message.id}/feedback`, { method: "POST", body: JSON.stringify({ rating, comment: text }) });
      onChange(message.id, res.feedback);
      setAsking(false); setComment("");
    } catch (err) { /* the buttons stay; nothing was saved */ }
    setBusy(false);
  }
  function choose(rating) {
    if (current === rating) return send("none");
    if (rating === "down") { setAsking(true); return send("down"); }
    return send(rating);
  }
  return (
    <div className="chat-feedback">
      <button type="button" className={"btn btn-small btn-outline" + (current === "up" ? " is-on" : "")} aria-pressed={current === "up"} disabled={busy} onClick={() => choose("up")} aria-label="Helpful">Helpful</button>
      <button type="button" className={"btn btn-small btn-outline" + (current === "down" ? " is-on" : "")} aria-pressed={current === "down"} disabled={busy} onClick={() => choose("down")} aria-label="Not helpful">Not helpful</button>
      {current && !asking && <span className="muted" role="status">{FEEDBACK[current]}</span>}
      {asking && (
        <span className="chat-feedback-comment">
          <input type="text" maxLength={500} placeholder="What was wrong? (optional)" aria-label="What was wrong with the answer" value={comment} onChange={(e) => setComment(e.target.value)} />
          <button type="button" className="btn btn-small btn-primary" disabled={busy} onClick={() => send("down", comment)}>Send</button>
        </span>
      )}
    </div>
  );
}

function AssistantInner() {
  const repoId = window.location.pathname.split("/").filter(Boolean)[1];
  const [repo, setRepo] = useState(null);
  const [info, setInfo] = useState(null);
  const [convos, setConvos] = useState([]);
  const [cid, setCid] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const endRef = useRef(null);

  const loadConvos = useCallback(async () => {
    try { setConvos((await api(`/api/assistant/repositories/${encodeURIComponent(repoId)}/conversations`)).conversations); } catch (err) { /* sidebar only */ }
  }, [repoId]);

  useEffect(() => {
    (async () => {
      try {
        setRepo((await api(`/api/repositories/${encodeURIComponent(repoId)}`)).repository);
        setInfo(await api("/api/assistant/info"));
      } catch (err) { setError(err.message); }
    })();
    loadConvos();
  }, [repoId, loadConvos]);

  useEffect(() => { if (endRef.current && endRef.current.scrollIntoView) endRef.current.scrollIntoView({ block: "end" }); }, [messages, busy]);

  async function open(id) {
    setError("");
    try { const res = await api(`/api/assistant/conversations/${id}`); setCid(id); setMessages(res.conversation.messages); } catch (err) { setError(err.message); }
  }
  function fresh() { setCid(null); setMessages([]); setError(""); }
  async function remove(id) {
    try { await api(`/api/assistant/conversations/${id}`, { method: "DELETE" }); if (id === cid) fresh(); loadConvos(); } catch (err) { setError(err.message); }
  }

  async function ask(text) {
    const question = (text ?? input).trim();
    if (!question || busy) return;
    setBusy(true); setError(""); setInput("");
    setMessages((m) => [...m, { id: "pending", role: "user", content: question }]);
    try {
      const res = await api(`/api/assistant/repositories/${encodeURIComponent(repoId)}/chat`, { method: "POST", body: JSON.stringify({ message: question, conversation_id: cid }) });
      setCid(res.conversation_id);
      setMessages((m) => [...m.filter((x) => x.id !== "pending"), res.user_message, res.message]);
      loadConvos();
    } catch (err) {
      setMessages((m) => m.filter((x) => x.id !== "pending"));
      setInput(question);
      setError(err.message);
    }
    setBusy(false);
  }
  function setFeedback(messageId, feedback) { setMessages((all) => all.map((m) => (m.id === messageId ? { ...m, feedback } : m))); }

  const ready = repo && repo.status === "ready";
  return (
    <>
      <Header />
      <main className="container repos-page">
        <p><a href={`/repositories/${encodeURIComponent(repoId)}`}>&larr; {repo ? repo.name : "Repository"}</a></p>
        <div className="repos-head"><div><h1>Ask about {repo ? repo.name : "your repository"}</h1>
          <p className="muted">Answers are built from the code in this repository and show the files they rely on. {info && !info.llm && "No language model is configured, so answers are assembled directly from the code found."}</p></div></div>
        {error && <div className="banner banner-error" role="alert">{error}</div>}
        {repo && !ready && <div className="banner" role="status">This repository is {repo.status}. You can ask questions once it is ready.</div>}
        {repo && ready && !(repo.semantic && repo.semantic.status === "ready") && <div className="banner" role="status">No search index yet: answers use a keyword scan. <a href={`/repositories/${encodeURIComponent(repoId)}#search-index`}>Build the index</a> for better results.</div>}

        <div className="chat-layout">
          <aside className="card chat-side" aria-label="Conversations">
            <button type="button" className="btn btn-primary btn-small btn-block" onClick={fresh}>New conversation</button>
            <ul className="chat-convos">
              {convos.length === 0 && <li className="muted">No conversations yet.</li>}
              {convos.map((c) => (
                <li key={c.id} className={c.id === cid ? "is-current" : ""}>
                  <button type="button" className="link-button" onClick={() => open(c.id)} aria-current={c.id === cid}>{c.title}</button>
                  <button type="button" className="link-button muted" aria-label={`Delete conversation ${c.title}`} onClick={() => remove(c.id)}>&times;</button>
                </li>
              ))}
            </ul>
          </aside>

          <section className="card chat-main" aria-label="Chat">
            <div className="chat-log" role="log" aria-live="polite">
              {messages.length === 0 && (
                <div className="chat-empty">
                  <p>Try one of these:</p>
                  <div className="chat-suggest">{(info ? info.suggestions : []).map((s) => <button type="button" key={s} className="btn btn-outline btn-small" disabled={!ready || busy} onClick={() => ask(s)}>{s}</button>)}</div>
                </div>
              )}
              {messages.map((m) => (
                <div key={m.id} className={`chat-msg chat-${m.role}`}>
                  {m.role === "user" ? <p>{m.content}</p> : (
                    <>
                      {!m.grounded && <div className="chat-ungrounded">Not grounded in your code</div>}
                      <ChatText text={m.content} />
                      <Refs refs={m.references || []} />
                      <Findings findings={m.findings || []} />
                      <Tasks tasks={m.tasks || []} />
                      {m.retrieval && m.retrieval.note && <p className="muted chat-note">{m.retrieval.note}</p>}
                      <Feedback conversationId={cid} message={m} onChange={setFeedback} />
                    </>
                  )}
                </div>
              ))}
              {busy && <div className="chat-msg chat-assistant muted" role="status">Reading your code...</div>}
              <div ref={endRef} />
            </div>
            <div className="chat-input">
              <label htmlFor="chat-q" className="sr-only">Your question</label>
              <textarea id="chat-q" rows={2} maxLength={2000} placeholder="Ask about this repository..." value={input} disabled={!ready}
                onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} />
              <button type="button" className="btn btn-primary" disabled={!ready || busy || !input.trim()} onClick={() => ask()}>Ask</button>
            </div>
          </section>
        </div>
      </main>
    </>
  );
}

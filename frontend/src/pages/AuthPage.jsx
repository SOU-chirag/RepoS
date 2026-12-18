import { useState } from "react";
import { api } from "../api.js";
import Header from "../components/Header.jsx";
import { useAuth } from "../auth.jsx";

/* One component for both /login and /register. */
export default function AuthPage({ mode }) {
  const register = mode === "register";
  const { setUser, githubEnabled } = useAuth();
  const params = new URLSearchParams(window.location.search);
  const next = params.get("next");
  const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard";   // never redirect off-site

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState(params.get("error") || "");     // e.g. a failed GitHub sign-in
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setErrors({}); setFormError(""); setBusy(true);
    try {
      const body = register ? { name, email, password } : { email, password };
      const result = await api(register ? "/api/auth/register" : "/api/auth/login", { method: "POST", body: JSON.stringify(body) });
      setUser(result.user);
      window.location.assign(register ? "/dashboard?welcome=1" : safeNext);
    } catch (err) {
      setErrors(err.fieldErrors || {});
      setFormError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const invalid = (key) => (errors[key] ? " invalid" : "");

  return (
    <>
      <Header />
      <main className="auth-main">
        <div className="card auth-card">
          <h1 className="auth-title">{register ? "Create your account" : "Welcome back"}</h1>
          <p className="muted">{register ? "Save your skills once and get recommendations that fit you." : "Log in to see your dashboard and recommendations."}</p>

          {githubEnabled && (
            <>
              <a className="btn btn-dark btn-block" href="/api/auth/github/login">Continue with GitHub</a>
              <div className="divider"><span>or</span></div>
            </>
          )}

          <form noValidate onSubmit={submit}>
            {register && (
              <div className={"field" + invalid("name")}>
                <label htmlFor="name">Your name</label>
                <input id="name" type="text" maxLength={60} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
                <span className="field-error">{errors.name || ""}</span>
              </div>
            )}
            <div className={"field" + invalid("email")}>
              <label htmlFor="email">E-mail</label>
              <input id="email" type="email" maxLength={254} autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
              <span className="field-error">{errors.email || ""}</span>
            </div>
            <div className={"field" + invalid("password")}>
              <label htmlFor="password">Password {register && <small>(8+ characters, with a letter and a number)</small>}</label>
              <input id="password" type="password" maxLength={128} autoComplete={register ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} />
              <span className="field-error">{errors.password || ""}</span>
            </div>
            {formError && <div className="banner banner-error" role="alert">{formError}</div>}
            <button className="btn btn-primary btn-block" type="submit" disabled={busy}>
              {busy ? <span className="spinner" /> : register ? "Create account" : "Log in"}
            </button>
          </form>

          <p className="auth-switch muted">
            {register ? <>Already have an account? <a href="/login">Log in</a></> : <>New to RepoLens? <a href="/register">Create an account</a></>}
          </p>
        </div>
      </main>
    </>
  );
}

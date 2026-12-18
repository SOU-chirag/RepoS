import { useState } from "react";
import { useAuth } from "../auth.jsx";

/* RepoLens mark: a lens ring with a code caret inside. */
function LensMark() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="11" cy="11" r="7" />
      <path d="m9 9-2 2 2 2M13 9l2 2-2 2" strokeWidth="1.8" />
      <path d="m20 20-3.6-3.6" />
    </svg>
  );
}

const USER_LINKS = [
  ["/discover", "Discover"],
  ["/repositories", "Repositories"],
  ["/search", "Code search"],
  ["/agent", "Agent"],
  ["/contributions", "Contributions"],
  ["/enterprise", "Enterprise"],
  ["/dashboard", "Dashboard"],
];

/* Shared top bar. Shows Login/Sign up for visitors and the workspace navigation for signed-in users. */
export default function Header({ homeLinks = false }) {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  const here = (href) => (path === href || path.startsWith(href + "/") ? "page" : undefined);

  return (
    <header className="site-header">
      <div className="container header-inner">
        <a className="brand" href="/">
          <span className="brand-mark"><LensMark /></span>
          RepoLens <span className="brand-version">2.0</span>
        </a>
        <button className="mobile-nav btn btn-outline btn-small" aria-expanded={open} aria-controls="primary-nav" onClick={() => setOpen(!open)}>{open ? "Close" : "Menu"}</button>
        <nav id="primary-nav" aria-label="Primary navigation" className={"nav" + (open ? " nav-open" : "")}>
          {homeLinks && <a href="/#find" className="nav-extra">Find issues</a>}
          {homeLinks && <a href="/#how" className="nav-extra">How it works</a>}
          {user ? (
            <>
              {USER_LINKS.map(([href, label]) => <a key={href} href={href} aria-current={here(href)}>{label}</a>)}
              <a href="/admin" className="nav-admin nav-push" aria-current={here("/admin")}>Admin</a>
              <span className="nav-user" title={user.name}>
                <span className="avatar">{user.avatar_url ? <img src={user.avatar_url} alt="" /> : user.name.slice(0, 1).toUpperCase()}</span>
                <button type="button" className="nav-button" onClick={logout}>Log out</button>
              </span>
            </>
          ) : (
            <>
              <a href="/admin" className="nav-admin nav-push" aria-current={here("/admin")}>Admin</a>
              {user === null ? (
                <>
                  <a href="/login" aria-current={here("/login")}>Log in</a>
                  <a href="/register" className="nav-cta">Sign up</a>
                </>
              ) : null}
            </>
          )}
        </nav>
      </div>
    </header>
  );
}

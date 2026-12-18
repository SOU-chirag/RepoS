import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "./api.js";

/* Holds the logged-in user for the whole app.
   user === undefined -> still checking   |   null -> logged out   |   object -> logged in
   The login itself is an HttpOnly cookie set by the server; JavaScript never sees the token. */
const AuthContext = createContext(null);
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(undefined);
  const [githubEnabled, setGithubEnabled] = useState(false);

  const refresh = useCallback(async () => {
    try { setUser((await api("/api/auth/me")).user); } catch (err) { setUser(null); }
  }, []);

  useEffect(() => {
    refresh();
    api("/api/auth/providers").then((p) => setGithubEnabled(!!p.github)).catch(() => {});
  }, [refresh]);

  useEffect(() => {
    if (!user) return;
    function heartbeat() {
      if (!document.hidden) {
        api("/api/presence", {
          method: "POST",
          body: JSON.stringify({ page: window.location.pathname || "/" }),
        }).catch(() => {});
      }
    }
    heartbeat();
    const timer = setInterval(heartbeat, 20000);
    document.addEventListener("visibilitychange", heartbeat);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", heartbeat);
    };
  }, [user]);

  async function logout() {
    try { await api("/api/auth/logout", { method: "POST" }); } catch (err) { /* cookie is cleared server-side anyway */ }
    setUser(null);
    window.location.assign("/");
  }

  return <AuthContext.Provider value={{ user, setUser, refresh, logout, githubEnabled }}>{children}</AuthContext.Provider>;
}

/* Wrap a page that needs a login: sends visitors to /login and remembers where they wanted to go. */
export function RequireLogin({ children }) {
  const { user } = useAuth();
  useEffect(() => {
    if (user === null) window.location.replace("/login?next=" + encodeURIComponent(window.location.pathname));
  }, [user]);
  if (!user) return <p className="muted center-note">Checking your login...</p>;
  return children;
}

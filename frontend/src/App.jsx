import Enterprise from "./pages/Enterprise.jsx";
import Discovery from "./pages/Discovery.jsx";
import { AuthProvider } from "./auth.jsx";
import Contributions from "./pages/Contributions.jsx";
import Admin from "./pages/Admin.jsx";
import Agent from "./pages/Agent.jsx";
import AgentRun from "./pages/AgentRun.jsx";
import Assistant from "./pages/Assistant.jsx";
import AuthPage from "./pages/AuthPage.jsx";
import CodeSearch from "./pages/CodeSearch.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Home from "./pages/Home.jsx";
import RepoDetail from "./pages/RepoDetail.jsx";
import Repositories from "./pages/Repositories.jsx";
import RunView from "./pages/RunView.jsx";

/* A path check is enough for these few pages (no router library needed). The Express gateway and the
   FastAPI server both fall back to index.html for these paths. */
function Page() {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  if (path === "/enterprise") return <Enterprise />;
  if (path === "/admin") return <Admin />;
  if (path === "/login") return <AuthPage mode="login" />;
  if (path === "/register") return <AuthPage mode="register" />;
  if (path === "/discover") return <Discovery />;
  if (path === "/contributions") return <Contributions />;
  if (path === "/dashboard") return <Dashboard />;
  if (path === "/repositories") return <Repositories />;
  if (path === "/search") return <CodeSearch />;
  if (path === "/agent") return <Agent />;
  if (path.startsWith("/agent/")) return <AgentRun />;
  if (/^\/repositories\/[^/]+\/assistant$/.test(path)) return <Assistant />;
  if (path.startsWith("/repositories/")) return <RepoDetail />;
  if (path.startsWith("/runs/")) return <RunView />;
  return <Home />;
}

export default function App() {
  return <AuthProvider><Page /></AuthProvider>;
}

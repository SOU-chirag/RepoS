/* RepoLens - Node.js / Express REST gateway.
 *
 *   React app (frontend/dist)  --->  Express (this file, port 3000)  --->  Python engine (FastAPI, port 8000)
 *                                                                              |-- scikit-learn / rule-based scoring
 *                                                                              |-- GitHub REST API
 *                                                                              '-- MongoDB
 *
 * Express is the single public entry point: it serves the built React app, protects the API with
 * request logging + rate limiting, and forwards every /api/* call to the Python engine.
 */
const path = require("path");
const fs = require("fs");
const express = require("express");
const morgan = require("morgan");
const rateLimit = require("express-rate-limit");
const { createProxyMiddleware } = require("http-proxy-middleware");

function createApp({ engineUrl, distDir, logger = true } = {}) {
  engineUrl = engineUrl || process.env.ENGINE_URL || "http://127.0.0.1:8000";
  distDir = distDir || path.resolve(__dirname, "..", "frontend", "dist");

  const app = express();
  app.disable("x-powered-by");
  if (process.env.TRUST_EDGE === "true") app.set("trust proxy", 1);
  app.use((req, res, next) => {
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader("X-Frame-Options", "DENY");
    res.setHeader("Referrer-Policy", "no-referrer");
    next();
  });
  if (logger) app.use(morgan(":method :status :response-time ms"));

  // Gateway's own health check (does not need the Python engine to be running).
  app.get("/gateway/health", (req, res) => res.json({ status: "ok", service: "repolens-express-gateway", engine: engineUrl }));

  // Each search uses GitHub quota and CPU, so limit it harder than the other endpoints.
  const searchLimiter = rateLimit({
    windowMs: 60 * 1000, limit: Number(process.env.SEARCH_RATE_LIMIT || 30), standardHeaders: true, legacyHeaders: false,
    message: { detail: "Too many searches. Please wait a minute and try again." },
  });
  const apiLimiter = rateLimit({
    windowMs: 60 * 1000, limit: Number(process.env.API_RATE_LIMIT || 300), standardHeaders: true, legacyHeaders: false,
    message: { detail: "Too many requests. Please slow down." },
  });
  // Login / sign-up are brute-force targets: allow only a few attempts per minute per IP.
  const authLimiter = rateLimit({
    windowMs: 60 * 1000, limit: Number(process.env.AUTH_RATE_LIMIT || 10), standardHeaders: true, legacyHeaders: false,
    message: { detail: "Too many login attempts. Please wait a minute and try again." },
  });
  // Uploads and GitHub imports cost bandwidth, disk and CPU: allow only a few per minute per IP.
  const repoWriteLimiter = rateLimit({
    windowMs: 60 * 1000, limit: Number(process.env.REPO_RATE_LIMIT || 20), standardHeaders: true, legacyHeaders: false,
    message: { detail: "Too many uploads or imports. Please wait a minute and try again." },
  });
  // Semantic code search embeds the query (CPU work): limit it like the recommendation search.
  const codeSearchLimiter = rateLimit({
    windowMs: 60 * 1000, limit: Number(process.env.CODE_SEARCH_RATE_LIMIT || 60), standardHeaders: true, legacyHeaders: false,
    message: { detail: "Too many code searches. Please wait a minute and try again." },
  });
  // Starting an agent run triggers many GitHub requests: allow only a few per minute per IP.
  const agentStartLimiter = rateLimit({
    windowMs: 60 * 1000, limit: Number(process.env.AGENT_START_RATE_LIMIT || 6), standardHeaders: true, legacyHeaders: false,
    message: { detail: "Too many agent runs started. Please wait a minute and try again." },
  });
  // The assistant embeds the question and may call an LLM: limit it like the agent start.
  const assistantLimiter = rateLimit({
    windowMs: 60 * 1000, limit: Number(process.env.ASSISTANT_RATE_LIMIT || 20), standardHeaders: true, legacyHeaders: false,
    message: { detail: "Too many questions. Please wait a minute and try again." },
  });
  app.post("/api/assistant/repositories/:id/chat", assistantLimiter);
  app.post(["ask","onboard","devops","review","impact"].map(x => "/api/orgs/:org/"+x), assistantLimiter);
  const maxUploadBytes = (Number(process.env.MAX_UPLOAD_MB || 50) + 1) * 1024 * 1024;
  // Turn away oversized uploads from the Content-Length header, before any of the body is streamed to the engine.
  app.post(["/api/repositories/upload", "/api/repositories/:id/reupload"], (req, res, next) => {
    const length = Number(req.headers["content-length"] || 0);
    if (length > maxUploadBytes) {
      return res.status(413).json({ detail: `The file is too large. The limit is ${Math.floor(maxUploadBytes / 1048576) - 1} MB.` });
    }
    next();
  });
  app.post(["/api/repositories/upload", "/api/repositories/import", "/api/repositories/:id/reupload", "/api/repositories/:id/sync", "/api/repositories/:id/push", "/api/repositories/:id/reindex"], repoWriteLimiter);
  app.get("/api/search/code", codeSearchLimiter);
  app.post("/api/agent/runs", agentStartLimiter);
  app.post(["/api/agent/runs/:id/decision", "/api/agent/runs/:id/retry"], repoWriteLimiter);
  app.post(["/api/auth/login", "/api/auth/register"], authLimiter);
  app.post("/api/recommendations", searchLimiter);
  app.use("/api", apiLimiter);

  // REST API: forward to the Python engine. (No body parser here, so the raw body is streamed through.)
  app.use(createProxyMiddleware({
    target: engineUrl, changeOrigin: true, pathFilter: "/api",
    timeout: 60000, proxyTimeout: 60000,      // a live GitHub search can take 5-20 seconds
    on: {
      error: (err, req, res) => {
        if (res.headersSent || typeof res.writeHead !== "function") return;
        res.writeHead(502, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ detail: "The RepoLens Python engine is not reachable. Start it with: uvicorn backend.app.main:app --port 8000" }));
      },
    },
  }));

  // React single-page app: static files, with index.html as fallback for /admin, /login, /dashboard ...
  if (fs.existsSync(path.join(distDir, "index.html"))) {
    app.use(express.static(distDir));
    app.get("*", (req, res) => res.sendFile(path.join(distDir, "index.html")));
  } else {
    app.get("/", (req, res) => res.status(200).type("text/plain")
      .send("RepoLens gateway is running, but the React app is not built yet.\nRun: cd frontend && npm install && npm run build"));
  }
  return app;
}

module.exports = { createApp };

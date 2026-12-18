const test = require("node:test");
const assert = require("node:assert");
const http = require("node:http");
const { createApp } = require("../app");

function listen(app) {
  return new Promise((resolve) => { const s = app.listen(0, () => resolve(s)); });
}

test("gateway health works without the engine", async () => {
  const s = await listen(createApp({ engineUrl: "http://127.0.0.1:1", logger: false }));
  const r = await fetch(`http://127.0.0.1:${s.address().port}/gateway/health`);
  assert.strictEqual(r.status, 200);
  assert.strictEqual((await r.json()).status, "ok");
  s.close();
});

test("returns JSON 502 when the Python engine is down", async () => {
  const s = await listen(createApp({ engineUrl: "http://127.0.0.1:1", logger: false }));
  const r = await fetch(`http://127.0.0.1:${s.address().port}/api/health`);
  assert.strictEqual(r.status, 502);
  assert.match((await r.json()).detail, /engine/i);
  s.close();
});

test("forwards GET and POST (with body) to the engine", async () => {
  const engine = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => { res.setHeader("Content-Type", "application/json"); res.end(JSON.stringify({ path: req.url, method: req.method, body })); });
  });
  await new Promise((r) => engine.listen(0, r));
  const s = await listen(createApp({ engineUrl: `http://127.0.0.1:${engine.address().port}`, logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;
  const get = await (await fetch(`${base}/api/admin/runs?limit=5`)).json();
  assert.deepStrictEqual([get.path, get.method], ["/api/admin/runs?limit=5", "GET"]);
  const post = await (await fetch(`${base}/api/feedback`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ helpful: true }) })).json();
  assert.strictEqual(post.method, "POST");
  assert.strictEqual(JSON.parse(post.body).helpful, true);
  s.close(); engine.close();
});

test("serves the React app and falls back to index.html for /admin", async () => {
  const s = await listen(createApp({ engineUrl: "http://127.0.0.1:1", logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;
  for (const p of ["/", "/admin"]) {
    const r = await fetch(base + p);
    assert.strictEqual(r.status, 200);
    assert.match(await r.text(), /<div id="root">/);
  }
  s.close();
});

test("rate limits repeated searches", async () => {
  process.env.SEARCH_RATE_LIMIT = "2";
  const s = await listen(createApp({ engineUrl: "http://127.0.0.1:1", logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;
  const codes = [];
  for (let i = 0; i < 3; i++) codes.push((await fetch(`${base}/api/recommendations`, { method: "POST" })).status);
  assert.strictEqual(codes[2], 429);
  s.close(); delete process.env.SEARCH_RATE_LIMIT;
});

test("passes login cookies and OAuth redirects through the gateway unchanged", async () => {
  const engine = http.createServer((req, res) => {
    if (req.url.startsWith("/api/auth/github/callback")) { res.writeHead(302, { Location: "/dashboard", "Set-Cookie": "repolens_token=abc; HttpOnly; Path=/" }); return res.end(); }
    res.writeHead(200, { "Content-Type": "application/json", "Set-Cookie": "repolens_token=abc; HttpOnly; Path=/" });
    res.end(JSON.stringify({ cookie: req.headers.cookie || null }));
  });
  await new Promise((r) => engine.listen(0, r));
  const s = await listen(createApp({ engineUrl: `http://127.0.0.1:${engine.address().port}`, logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;

  const login = await fetch(`${base}/api/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  assert.match(login.headers.get("set-cookie"), /repolens_token=abc; HttpOnly/);
  const me = await (await fetch(`${base}/api/auth/me`, { headers: { Cookie: "repolens_token=abc" } })).json();
  assert.strictEqual(me.cookie, "repolens_token=abc");           // the browser's cookie reaches the engine

  const cb = await fetch(`${base}/api/auth/github/callback?code=1&state=2`, { redirect: "manual" });
  assert.strictEqual(cb.status, 302);
  assert.strictEqual(cb.headers.get("location"), "/dashboard");
  s.close(); engine.close();
});

test("rate limits repeated login attempts", async () => {
  process.env.AUTH_RATE_LIMIT = "2";
  const s = await listen(createApp({ engineUrl: "http://127.0.0.1:1", logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;
  const codes = [];
  for (let i = 0; i < 3; i++) codes.push((await fetch(`${base}/api/auth/login`, { method: "POST" })).status);
  assert.strictEqual(codes[2], 429);
  s.close(); delete process.env.AUTH_RATE_LIMIT;
});

test("falls back to index.html for /login, /register and /dashboard", async () => {
  const s = await listen(createApp({ engineUrl: "http://127.0.0.1:1", logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;
  for (const p of ["/login", "/register", "/dashboard", "/runs/abc"]) {
    const r = await fetch(base + p);
    assert.strictEqual(r.status, 200);
    assert.match(await r.text(), /<div id="root">/);
  }
  s.close();
});

test("rejects oversized uploads before forwarding them", async () => {
  let reached = false;
  const engine = http.createServer((req, res) => { reached = true; res.end("{}"); });
  await new Promise((r) => engine.listen(0, r));
  const s = await listen(createApp({ engineUrl: `http://127.0.0.1:${engine.address().port}`, logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;
  // Node's fetch refuses a wrong content-length itself, so send a raw request
  const status = await new Promise((resolve) => {
    const req = http.request(`${base}/api/repositories/upload`, { method: "POST", headers: { "content-length": String(500 * 1024 * 1024), "content-type": "multipart/form-data; boundary=x" } },
      (res) => { res.resume(); resolve(res.statusCode); });
    req.on("error", () => resolve(0));
    req.end("x");
  });
  assert.strictEqual(status, 413);
  assert.strictEqual(reached, false);
  s.close(); engine.close();
});

test("rate-limits repository uploads and imports", async () => {
  process.env.REPO_RATE_LIMIT = "2";
  const engine = http.createServer((req, res) => { res.setHeader("Content-Type", "application/json"); res.end("{}"); });
  await new Promise((r) => engine.listen(0, r));
  const s = await listen(createApp({ engineUrl: `http://127.0.0.1:${engine.address().port}`, logger: false }));
  const base = `http://127.0.0.1:${s.address().port}`;
  const codes = [];
  for (let i = 0; i < 4; i++) {
    codes.push((await fetch(`${base}/api/repositories/import`, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" })).status);
  }
  delete process.env.REPO_RATE_LIMIT;
  assert.deepStrictEqual(codes, [200, 200, 429, 429]);
  s.close(); engine.close();
});

test("code search is rate limited and the limit is JSON", async () => {
  process.env.CODE_SEARCH_RATE_LIMIT = "2";
  const engine = http.createServer((req, res) => { res.setHeader("Content-Type", "application/json"); res.end("{}"); });
  await new Promise((r) => engine.listen(0, r));
  const s = await listen(createApp({ engineUrl: `http://127.0.0.1:${engine.address().port}`, logger: false }));
  const url = `http://127.0.0.1:${s.address().port}/api/search/code?q=auth`;
  const codes = [];
  for (let i = 0; i < 3; i++) codes.push((await fetch(url)).status);
  assert.deepStrictEqual(codes, [200, 200, 429]);
  assert.match((await (await fetch(url)).json()).detail, /code searches/i);
  delete process.env.CODE_SEARCH_RATE_LIMIT;
  s.close(); engine.close();
});

test("starting agent runs is rate limited", async () => {
  process.env.AGENT_START_RATE_LIMIT = "2";
  const engine = http.createServer((req, res) => { res.setHeader("Content-Type", "application/json"); res.end("{}"); });
  await new Promise((r) => engine.listen(0, r));
  const s = await listen(createApp({ engineUrl: `http://127.0.0.1:${engine.address().port}`, logger: false }));
  const url = `http://127.0.0.1:${s.address().port}/api/agent/runs`;
  const post = () => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  const codes = [];
  for (let i = 0; i < 3; i++) codes.push((await post()).status);
  assert.deepStrictEqual(codes, [200, 200, 429]);
  assert.match((await (await post()).json()).detail, /agent runs/i);
  assert.strictEqual((await fetch(`http://127.0.0.1:${s.address().port}/api/agent/runs`)).status, 200);   // reading is not limited by it
  delete process.env.AGENT_START_RATE_LIMIT;
  s.close(); engine.close();
});


test("the assistant chat endpoint is rate limited by the gateway", async () => {
  process.env.ASSISTANT_RATE_LIMIT = "2";
  const engine = http.createServer((req, res) => { res.setHeader("Content-Type", "application/json"); res.end("{}"); });
  await new Promise((r) => engine.listen(0, r));
  const s = await listen(createApp({ engineUrl: `http://127.0.0.1:${engine.address().port}`, logger: false }));
  const url = `http://127.0.0.1:${s.address().port}/api/assistant/repositories/abc/chat`;
  const codes = [];
  for (let i = 0; i < 3; i++) codes.push((await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).status);
  delete process.env.ASSISTANT_RATE_LIMIT;
  assert.deepStrictEqual(codes, [200, 200, 429]);
  s.close(); engine.close();
});

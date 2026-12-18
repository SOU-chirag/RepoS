# GitHub access update

This ZIP contains the built React frontend. Keep your existing .env, MongoDB database and repository storage. To update a local copy, stop the app and back it up. Copy the backend/app/repositories/routes.py file, frontend/src/components/AddRepository.jsx, PushToGitHub.jsx and GitHubCheck.jsx and frontend/dist into the matching project folders. Restart the backend and gateway. If using Compose, rebuild with docker compose up -d --build from your existing project root. Refresh the browser.

Without OAuth, use a public repository URL directly. Enter a personal token only in RepoLens on trusted localhost or HTTPS. Check GitHub access performs read-only requests for your account and up to 100 repositories. It does not verify write permissions. A token is not saved across pages. Enter it again on the push screen. Use an initialized existing repository with a README, a fine-grained token for that selected repository and Contents read and write. For creation from the app GitHub also requires Administration write and access to the new repository. Workflow files can require Workflows write. Check access before enabling writes. Do not share tokens or .env.

POST /api/repositories/github/check requires a signed-in session and JSON with an optional token field. It uses the supplied token or connected user identity, never a shared server credential. A successful response contains login and repositories. The writable field reflects reported account permissions only.

## Upload a folder to GitHub

In the React app open My repositories > Upload Folder. Pick one project directory in a browser supporting webkitdirectory. Expand the file preview and exclude anything private before upload. Common secret filenames and dependency folders are filtered locally. This is not a content scanner. Custom .gitignore rules are not interpreted. Empty directories and Git history are not included.

Upload creates a personal RepoLens snapshot via POST /api/repositories/upload. The browser packs files in memory without compression. Default limits are 50 MB total, 25 MB per file and 500 changed files per GitHub push. The progress indicator measures preparation and transfer to RepoLens. Wait for analysis, then choose a new private or public repository or an existing writable destination. Connect GitHub with write permissions or supply a one-time token. Review the branch, visibility and commit message, then confirm Push to GitHub. Deletion of missing files is off by default. Creation and commit are separate GitHub requests. If a commit fails, check GitHub before retrying creation.

For updates, upload a fresh folder and select the existing GitHub target. To pull, import the GitHub repository using Import from GitHub, use Pull latest from GitHub, wait until ready and choose Download current ZIP. GET /api/repositories/{id}/download exports the owner's processed snapshot only. A folder upload does not become a linked Git checkout.

Checks: node frontend/folder.test.mjs and frontend production build passed. 135 targeted backend tests passed (folder, repositories, GitHub push and online presence). GitHub calls were simulated. Browser interaction and live GitHub writes were not verified.

# RepoLens 3.0 Enterprise

Open /enterprise after login. See [API](docs/EnterpriseAPI.md) and [architecture](docs/EnterpriseArchitecture.md). Personal features retain their existing ownership model. Run python -m pytest backend/tests and npm run build in frontend.

- Sprint 9 — New organization. Create and switch workspaces from Enterprise.

- Sprint 10 — Employees. Owner manages existing accounts by email. Admins can manage developers and viewers. Removal revokes shares.

- Sprint 11 — Repositories. First import via My repositories. Sharing publishes the ready GitHub snapshot to every member for analysis. Revoke before updating. Version changes invalidate access.

- Sprint 12 — Ask code. Ranks bounded excerpts by query terms. Answers are private to the requester. Enable ENTERPRISE_AI=true and LLM_ENABLED only with an approved provider. Selected code leaves the server.

- Sprint 13 — Onboarding. Generates a role-specific reading order, setup checklist and first change. Stores the start date and version per repository.

- Sprint 14 — PR review. Uses your connected GitHub identity to read the first 30 changed files. Reviews up to 16,000 patch characters. No GitHub writes.

- Sprint 15 — Impact. Builds a bounded import graph for Python and relative JavaScript or TypeScript imports. Traverses reverse edges and saves the latest result.

- Sprint 16 — Tasks. Developers and managers create work. Assignees or managers update status. Managers can reassign work.

- Sprint 17 — Knowledge. Searches literal text in organization articles. Authors and managers may revise by title. Only managers can delete.

- Sprint 18 — DevOps. Reads tracked deployment configuration. Generates a diagnostic plan with verification and rollback steps. Executes no commands.

- Sprint 19 — Security. Manager dashboard shows recent activity, denied access, membership and share counts. Records dashboard reads without storing request bodies.

See [AWS staging](docs/AWS.md). Build both Docker targets. Never use the development Compose stack for public deployment.

- Sprint 20 — Operations. Managers can record tenant counts and monitor AI configuration. Mongo indexes cover scoped timelines. AWS artifacts are under deploy and docs/AWS.md.

<!-- original --># RepoLens - AI-Assisted GitHub Repository and Issue Recommendation Platform

MCA mini project - **first 30% milestone**. RepoLens takes a user's skills, experience level and interests,
searches live GitHub repositories, scores every open issue against the profile and shows a
**match score (0-100)**, a **difficulty level** and the **skills to learn**. Users can submit feedback and an
admin can see basic statistics.

| Layer | Technology |
|---|---|
| Frontend | **React.js** (Vite), **HTML5**, **CSS3** |
| Backend (REST API gateway) | **Node.js with Express.js** - serves the React app, rate-limits and forwards `/api/*` |
| Recommendation engine | **Python** - rule-based scoring + **scikit-learn** TF-IDF / cosine similarity (FastAPI service, no paid AI API needed); optional LLM explanations |
| Database | MongoDB (via `pymongo`) |
| External API | GitHub REST API |

```
Browser (React) --> Express gateway :3000 --/api/*--> Python engine (FastAPI) :8000 --> MongoDB / GitHub API
```

## 1. Folder structure

```
RepoLens/
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI app and REST endpoints
│   │   ├── config.py          settings from .env
│   │   ├── database.py        MongoDB connection and indexes
│   │   ├── store.py           all database reads/writes (MongoStore class)
│   │   ├── schemas.py         input validation (Pydantic)
│   │   ├── user_service.py    all `users` collection reads/writes (accounts, profile, password)
│   │   ├── models/user.py     user request models + public JSON shape (never exposes the hash)
│   │   ├── auth/
│   │   │   ├── routes.py        /api/auth: register, login, logout, me, GitHub OAuth endpoints
│   │   │   ├── security.py      scrypt password hashing, JWT cookie, `get_current_user` route guard
│   │   │   └── github_oauth.py  GitHub OAuth authorization-code flow (talks to github.com only)
│   │   ├── assistant/         Sprint 5: repository chat - routes.py, service.py (answers, conversations, feedback), retrieval.py (intent, code retrieval, overview), review.py (bugs / smells / security checks)
│   │   ├── github_client.py   GitHub REST API client + caching
│   │   ├── recommender.py     scoring / difficulty / skills-to-learn engine
│   │   ├── skills_data.py     aliases, keywords, labels used by the engine
│   │   └── llm_helper.py      OPTIONAL LLM explanations
│   └── tests/                 pytest tests + browser UI check
├── frontend/                  React app (Vite): src/pages (Home, AuthPage, Dashboard, RunView, Admin), src/auth.jsx, src/components, src/style.css
├── frontend_legacy/           the earlier no-build HTML/CSS/JS version (fallback when React is not built)
├── server/                    Node.js + Express gateway: app.js, server.js, test/
├── scripts/                   check_db.py, live_github_check.py
├── docs/
│   ├── RepoLens_Project_Report.docx, RepoLens_Presentation.pptx
│   ├── data_dictionary.md, PROGRESS_CHECKLIST.md
│   ├── diagrams/              use case, activity, ER, class, architecture (.dot sources, .png, .svg)
│   ├── screenshots/           UI screenshots used in the report
│   └── test_results_*.txt, live_github_search_check.txt   real outputs of the test runs
├── requirements.txt
└── .env.example
```

## 2. Installation

1. Install **Python 3.10 or newer**, **Node.js 18 or newer** and **MongoDB Community Server** (or create a free MongoDB Atlas cluster).
2. Open a terminal in the project folder and create a virtual environment:
   ```bash
   python -m venv venv
   venv\Scripts\activate          # Windows
   source venv/bin/activate       # macOS / Linux
   pip install -r requirements.txt
   ```
3. Install and build the Node.js / React parts:
   ```bash
   cd frontend && npm install && npm run build && cd ..
   cd server && npm install && cd ..
   ```
4. Create your settings file:
   ```bash
   copy .env.example .env         # Windows      (macOS/Linux: cp .env.example .env)
   ```
   Open `.env` and set at least:
   * `MONGO_URI` - `mongodb://localhost:27017` for a local server, or your Atlas connection string
   * `ADMIN_KEY` - the password for the admin page
   * `GITHUB_TOKEN` - **strongly recommended** (see note below)

> **GitHub rate limits.** Without a token GitHub allows only 10 search requests per minute and 60 other
> requests per hour **per IP address**, and one RepoLens search uses up to 9 requests. Create a free token at
> *GitHub -> Settings -> Developer settings -> Personal access tokens* (no scopes needed for public data) and put
> it in `.env`. Responses are also cached in MongoDB for 60 minutes (`CACHE_TTL_MINUTES`).

## 3. Check the database connection

Start MongoDB, then run from the project root:
```bash
python scripts/check_db.py
```
You should see `OK server version ...`, `OK write / read / delete works` and the list of collections.

## 4. Run the application

Start the **Python engine** (terminal 1) and the **Express gateway** (terminal 2):
```bash
# terminal 1 - Python recommendation engine (FastAPI)
cd backend
uvicorn app.main:app --reload --port 8000

# terminal 2 - Node.js / Express gateway (serves the React app and forwards /api to the engine)
cd server
npm start
```
* Website: <http://localhost:3000>
* Admin dashboard: <http://localhost:3000/admin> (log in with `ADMIN_KEY`)
* Interactive API docs of the Python engine (Swagger): <http://localhost:8000/docs>
* Gateway health check: <http://localhost:3000/gateway/health>

Settings (optional, in `.env`): `PORT` (gateway port, default 3000), `ENGINE_URL` (default `http://127.0.0.1:8000`),
`SEARCH_RATE_LIMIT` (searches per minute per IP, default 30).

**React development mode** (hot reload): run both servers above, then `cd frontend && npm run dev` and open
<http://localhost:5173> (Vite forwards `/api` to the gateway).

**Python only (no Node.js):** the engine alone still works at <http://localhost:8000>. If `frontend/dist` exists it serves
the React app, otherwise it serves the older `frontend_legacy/` pages.

If MongoDB is not running the server still starts; the home page shows "MongoDB is not reachable" and API calls
return `503` with a clear message. If the Python engine is not running, the gateway answers `502` with a clear message.

## 5. REST API summary

"Login" = **Auth** column. Protected routes answer `401` without a valid login (cookie or `Authorization: Bearer <jwt>`).

| Method | URL | Auth | Purpose |
|---|---|---|---|
| GET | `/api/health` | - | server, database and configuration status |
| POST | `/api/auth/register` | - | create an account (name, e-mail, password) and log in |
| POST | `/api/auth/login` | - | log in; sets the HttpOnly `repolens_token` cookie |
| POST | `/api/auth/logout` | - | clear the cookie |
| GET | `/api/auth/me` | login | the logged-in user |
| GET | `/api/auth/providers` | - | `{"github": true/false}` - is GitHub sign-in configured |
| GET | `/api/auth/github/login` | - | redirect to GitHub (starts OAuth) |
| GET | `/api/auth/github/callback` | - | GitHub returns here; creates/finds the user, sets the cookie, redirects to `/dashboard` |
| GET | `/api/dashboard` | login | profile + own stats + own recent searches |
| GET / PATCH | `/api/users/me` | login | read / update name, experience level, skills, interests, bio |
| POST | `/api/users/me/password` | login | change password (logs out all other devices) |
| POST | `/api/recommendations` | login | search; any field left out of the body comes from the saved profile |
| GET | `/api/recommendations/{run_id}` | login | read one of **your own** saved runs (others' runs return 404) |
| POST | `/api/feedback` | login | save rating / thumbs / comment (linked run/profile must be yours) |
| GET | `/api/assistant/info` | login | assistant capabilities and example questions |
| POST | `/api/assistant/repositories/{id}/chat` | login | ask a question about **your own** repository `{message, conversation_id?}`; answer + file references |
| GET | `/api/assistant/repositories/{id}/review` | login | static review: bugs, code smells, security findings, improvements, tasks (`?category=`) |
| GET | `/api/assistant/repositories/{id}/conversations` | login | my conversations about this repository |
| GET / DELETE | `/api/assistant/conversations/{id}` | login | read / delete one conversation |
| POST | `/api/assistant/conversations/{id}/messages/{mid}/feedback` | login | `{rating: up\|down\|none, comment}` on an answer |
| GET | `/api/admin/stats` | admin key | counts, average rating, top skills (header `X-Admin-Key`) |
| GET | `/api/admin/feedback` | admin key | recent feedback |
| GET | `/api/admin/runs` | admin key | recent searches |

Example (an empty body uses the skills saved on your profile):
```bash
curl -c jar.txt -X POST http://localhost:8000/api/auth/register -H "Content-Type: application/json" \
  -d '{"name":"Asha Patel","email":"asha@example.com","password":"Passw0rdOK"}'
curl -b jar.txt -X PATCH http://localhost:8000/api/users/me -H "Content-Type: application/json" \
  -d '{"experience_level":"beginner","skills":["Python","Django"],"interests":["web development"]}'
curl -b jar.txt -X POST http://localhost:8000/api/recommendations
```

### Accounts, login and GitHub sign-in (Sprint 1)
* Passwords are hashed with scrypt (random salt); the plain password is never stored or returned.
* A login is a signed JWT in an **HttpOnly, SameSite=Lax** cookie, so page scripts cannot read it. Changing the password invalidates every older token.
* Set `JWT_SECRET` (32+ random characters) in `.env`, and `COOKIE_SECURE=true` when serving over https.
* Every profile, search run and feedback record stores the owner's `user_id`; users can only read their own.
* **GitHub sign-in (optional):** create an OAuth App (GitHub > Settings > Developer settings > OAuth Apps) with callback URL `http://localhost:3000/api/auth/github/callback`, then put `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET` in `.env`. Without them the button is hidden. A GitHub login whose e-mail matches an existing *password* account is refused (it does not auto-link) because sign-up does not verify e-mail ownership.
* Existing records from before accounts have no `user_id`, so no user can open them (the admin dashboard still counts them).

## 6. How the recommendation works

Each open issue gets a score out of 100:

| Part | Max | Idea |
|---|---|---|
| Skill match | 40 | repo language / issue text mentions the user's skills |
| Interest match | 20 | issue or repo relates to the user's interests |
| Difficulty fit | 25 | estimated difficulty is close to the user's level |
| Project health | 10 | stars and how recently the issue was updated |
| Issue quality | 5 | beginner-friendly label, clear description, not heavily debated |

Difficulty (Beginner / Intermediate / Advanced) is estimated from labels, title words, description length and number
of comments. "Skills to learn" are technologies found in the issue/repository that the user did not list.
See `backend/app/recommender.py` (heavily commented).

**scikit-learn part.** For every search, `TextSimilarity` builds a TF-IDF matrix (`TfidfVectorizer`) from the candidate
issue texts plus the user's profile text (skills, interests and their keywords) and computes the cosine similarity
(`cosine_similarity`) between the profile and each issue. The similarity (scaled so the best issue of the search is 1.0)
is blended into the skill and interest parts: `part = 0.7 x keyword rules + 0.3 x TF-IDF similarity`.
Words that appear in every issue get a low weight, specific words count more. If scikit-learn is not installed the
engine falls back to the pure rule-based scores.

## 7. Optional LLM explanations

Set in `.env`: `LLM_ENABLED=true`, `LLM_API_URL`, `LLM_MODEL` (and `LLM_API_KEY` if the provider needs one). Any
OpenAI-compatible chat endpoint works, including a free local Ollama server. A checkbox then appears on the form and
the top 3 results get a two-sentence explanation. If the LLM fails, recommendations still work.
**Status:** implemented and unit-tested with the failure path; it has **not** been tested against a live LLM provider.

## 8. Running the tests

```bash
cd backend
python -m pytest -v            # 44 tests (uses an in-memory MongoDB imitation, see note)
python tests/ui_check.py       # real Chromium browser test of the React app (needs: pip install playwright && playwright install chromium)
cd ../server
npm test                       # 5 tests for the Express gateway (proxying, 502 handling, rate limit, React fallback)
```
`ui_check.py` needs the React app built (`cd frontend && npm run build`). To run it through the Express gateway too:
start the gateway with `ENGINE_URL=http://127.0.0.1:8765 npm start` and run `UI_BASE=http://127.0.0.1:3000 python tests/ui_check.py`.
Note: most pytest tests use `mongomock` so they run anywhere; they do **not** prove a real MongoDB server works.
Use `python scripts/check_db.py` for that. See `docs/RepoLens_Project_Report.docx`, chapter 9 (Testing), for exactly what was and was not verified.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| "MongoDB is not reachable" | start `mongod` / check `MONGO_URI`; run `python scripts/check_db.py` |
| "GitHub API rate limit reached" | set `GITHUB_TOKEN` in `.env`, or wait a minute |
| Admin login says "Wrong admin key" | use the `ADMIN_KEY` from `.env` (default `change-me`); restart the server after editing `.env` |
| Gateway says "Python engine is not reachable" (502) | start `uvicorn app.main:app --port 8000` (or fix `ENGINE_URL`) |
| Browser shows "React app is not built yet" | run `cd frontend && npm install && npm run build` |


## Sprint 2 - My Repositories (upload, import, update, delete)

Open **My repositories** (`/repositories`) after logging in.

| Action | How |
|---|---|
| Upload | ZIP up to 50 MB. Validated (signature, size, entry count, zip-bomb ratio, encryption, unsafe paths) before anything is stored. |
| Import | Public GitHub repository by URL (`https://github.com/owner/repo`, optional branch or `/tree/<branch>`). |
| Private repositories | (a) **Connect GitHub** button (OAuth, token stored encrypted) or (b) a personal access token pasted into the form (used once, not stored; a fine-grained, read-only *Contents* token is the safest). |
| Status | `processing` -> `ready` or `failed`; a failed *update* keeps the old copy and shows the error. |
| Update | ZIP repositories: *Upload new version*. GitHub repositories: *Sync from GitHub*. The old copy is replaced atomically only after the new one is fully processed. |
| Delete | Removes the RepoLens copy, its file index and every record tied to it. The GitHub original is never contacted. |

Backend: `backend/app/repositories/` - `routes.py` (REST), `upload.py` (validation + safe extraction), `github_import.py` (read-only GitHub download),
`github_connect.py` (private access, token encryption), `analyzer.py` (languages + frameworks), `storage.py` (disk), `service.py` (rules + MongoDB), `schemas.py`.

API: `GET /api/repositories`, `POST /upload`, `POST /import`, `GET /{id}`, `GET /{id}/files`, `POST /{id}/reupload`, `POST /{id}/sync`,
`DELETE /{id}`, `GET|DELETE /github/connection`, plus `GET /api/auth/github/connect` (+ `/callback/connect`).

### Security properties (each has automated tests in `backend/tests/test_repositories.py`)
* **Isolation** - every query filters on the owner's id; someone else's repository answers `404`, exactly like a missing one.
* **Never executed** - uploaded files are streamed to disk as inert data (mode 0644, `O_EXCL|O_NOFOLLOW`) and analysed by reading text
  (manifests via JSON/regex). There is no subprocess, `exec`, install or import of repository code anywhere; no endpoint serves the files.
* **Safe extraction** - rejects `..`, absolute/drive paths, control characters, duplicates, encrypted entries; skips symlinks/special files;
  limits are enforced on bytes actually written (defeats forged headers and overlapping-entry bombs).
* **GitHub only changes when you push** - import, sync, listing and delete use `requests.get` only (delete makes no GitHub call at all). Writes live in
  one module, `github_push.py`, guarded by an architecture test. Tokens go to `api.github.com` only (not the pre-signed download host), are never stored
  on repository records, logged or returned. The server's shared `GITHUB_TOKEN` can only fetch *public* repositories.
* **Deletion** - files first (the record stays if that fails, so delete can be retried), then file index and the repository record.

Run the tests: `cd backend && python -m pytest` (162 tests) and `cd server && node --test test/gateway.test.js` (10 tests).
Note: `python-multipart` and `cryptography` were added to `requirements.txt`.


### Sprint 2b - GitHub sign-in connects your account: pull *and* push
* **Sign in with GitHub = connected.** The sign-in now asks GitHub for repository access (`GITHUB_LOGIN_SCOPE`, default `read:user user:email repo`)
  and stores the token encrypted. No separate "Connect" step; password users can still use the *Connect GitHub account* button or a one-time token.
* **Pull:** *Import from GitHub* lists **your own** GitHub repositories (public, private, organisation) to pick from; *Pull latest from GitHub* re-downloads a
  repository you imported. Read-only.
* **Push:** *Push to GitHub* (repository detail page) commits the RepoLens copy to your GitHub repository - its original, another one of yours, or a brand-new one.
  * You must tick a confirmation; nothing is written before that.
  * Default is a **new branch** (`repolens/update-<time>`), so your main branch is untouched. "Straight onto an existing branch" is a normal fast-forward, never a force-push.
  * Only new/changed files are uploaded (compared by git SHA-1). Files on GitHub that are not in the RepoLens copy are **kept** unless you tick *delete*.
  * `.env`, private keys, `.npmrc`, credentials files and similar are never uploaded. Write permission is checked first; archived repositories are refused.
  * Uses GitHub's Git Data API: no `git` binary, no checkout, nothing from the project is run.
* **Delete in RepoLens never deletes anything on GitHub** (including commits you pushed).
* API additions: `GET /api/repositories/github/repos`, `POST /api/repositories/{id}/push`. Limit: `MAX_PUSH_FILES` (default 500 changed files per push).

Trade-off to know: GitHub OAuth Apps only offer the broad `repo` scope (read **and** write to all your repositories). RepoLens writes only on an explicit push, but if you
prefer the narrowest access set `GITHUB_LOGIN_SCOPE="read:user user:email"` and paste a fine-grained token (Contents: read/write, one repository) when pushing.

## Sprint 3 - Semantic search (search code by meaning)

**What it does.** Every repository you add is cut into functions, classes, methods and snippets, turned into sentence
embeddings and stored in a vector index. `/search` then finds code by what it *does*: the query "Where is authentication
handled?" finds `check_credentials` or `issue_jwt` although neither name contains those words. The existing TF-IDF
recommendation engine is untouched; embeddings are an extra ingredient (rules 60 % + TF-IDF 20 % + meaning 20 %; without a
real model the blend is exactly the old 70/30).

**Install the real model (recommended).**
```
pip install -r requirements.txt
pip install sentence-transformers      # large (PyTorch); the first search/index downloads ~90 MB
```
Without it RepoLens still works with an offline keyword-style fallback and `/search` shows a notice.
After installing or changing `EMBEDDING_MODEL`, open a repository and press **Re-index** (repositories added before Sprint 3 need this once).

**Use it.** `/search` (header link "Search code"): type a question, optionally filter by repository, language, file
(`auth`, `src/*.py`) or kind. API: `GET /api/search/code?q=...&repo=<id>&language=Python&file=auth&kind=function&limit=10`;
`POST /api/repositories/<id>/reindex`; `GET /api/search/info`.

**Issue recommendations.** With a real model, embedding similarity joins the ranking, and the top issues show
"Related code in your repositories" (file, function, lines - the code itself is not stored in the recommendation run).

**Tuning.** `SEARCH_MIN_SCORE` (default 0.15) hides weak hits; raise it if you see noise, lower it if results are empty.
Other settings are in `.env.example`.

**Tests.** `cd backend && python -m pytest -q` (261 tests). They use a deterministic stand-in for the model; quality of the real
model on your code must be judged by trying it.

## Sprint 4 - Agentic AI engine (contribution agents)

**What it does.** `/agent` starts a team of five agents, orchestrated as a **LangGraph** workflow with one shared state:

| Agent | Reads | Produces |
|---|---|---|
| GitHub Discovery | GitHub search (GET) | ranked repositories with reasons (level-aware: beginners get approachable projects, not 30k-star giants) |
| Repository Analysis | repo info, README, file tree, manifests, CONTRIBUTING (GET); your own imported copy | what it is, frameworks, setup/test commands, maintainers' rules, health score |
| Issue Investigation | open issues, pull requests, the issue + comments (GET); your index or fetched source files | ranked shortlist; clarity, claim status, maintainer notes, **where in the code** it lives |
| Skill Gap | your profile + skills seen in your own repositories | have / confirm / to learn, with official docs links |
| Contribution Planning | everything above | step-by-step plan, draft comment, branch name, PR title and description |

**Human approval checkpoints** (LangGraph `interrupt`): you pick the repository, pick the issue, and approve / revise / reject the
plan. "Quick run" mode takes the best option automatically. The run waits as long as needed; its state is stored in MongoDB
(`agent_checkpoints`), so it survives a server restart.

**Conditional routing** (`docs/agent_graph.md` has the generated diagram): nothing found -> one broader search -> "no results";
unsuitable repository (archived, abandoned, no free issues) -> back to your repository choice; blocked issue (assigned, closed, a pull
request already fixes it) -> another issue; skill gap too large for your level -> an easier issue; plan revisions loop back (max 2).

**Retries and errors.** Temporary GitHub failures (network, 5xx) are retried by LangGraph's `RetryPolicy` with exponential back-off.
A rate limit, a 404 or a spent request budget stops the run with a clear message; **Retry** continues from the last checkpoint
(finished steps are not repeated). Optional lookups (README, CONTRIBUTING ...) become warnings instead of failures.

**Read-only by design.** The agents only issue GitHub GET requests (there is no write method in `agents/tools/`; a test makes any
POST/PUT/PATCH/DELETE fail), never run repository code, and never comment, fork, push or open pull requests. Forking, branching,
committing and the PR are steps for you (the plan gives drafts). Supervised code changes come in a later sprint.
Choices are checked on the server against the options that were offered, runs are private to their owner, and a run may make at most
`AGENT_MAX_GITHUB_CALLS` GitHub requests. Add a `GITHUB_TOKEN` in `.env`: without it GitHub allows only 60 requests per hour.

**Optional LLM.** With `LLM_ENABLED=true` the agents add short written explanations and mentor notes. All facts, routing, commands
and links come from code; text copied from GitHub is fenced as untrusted data in the prompts, and the model's reply is only displayed.

**API.** `POST /api/agent/runs` (goal, mode), `GET /api/agent/runs`, `GET /api/agent/runs/{id}`, `POST .../decision`,
`POST .../retry`, `POST .../cancel`, `DELETE .../{id}`, `GET /api/agent/info`. Code: `backend/app/agents/` (graph.py, state.py,
nodes/, tools/, prompts/, checkpointer.py, service.py, routes.py).

**Tests.** `cd backend && python -m pytest -q` (306 tests). `tests/agent_fakes.py` fakes the GitHub REST API underneath the real client.



## Sprint 5 - AI Repository Assistant

Open a repository and click **Ask the assistant** (`/repositories/<id>/assistant`).

* **Grounded answers.** For each question RepoLens retrieves code from *that* repository (Sprint 3 vector index; a keyword scan when the
  repository is not indexed yet) and answers from it. Every answer lists the files and line ranges it is based on. With no
  evidence it says so instead of guessing (the message is flagged "Not grounded in your code").
* **What you can ask:** architecture overview, "where is X configured", explain a function / class / file, security vulnerabilities,
  bugs and code smells, improvements, "which files should I modify to add X", and "generate development tasks".
* **Static review** (`assistant/review.py`): Python is parsed with `ast`, other languages use line patterns. 30 rules (eval/exec, shell=True,
  SQL built by string formatting, hard-coded secrets, disabled TLS checks, bare/ignored exceptions, mutable defaults, long / complex
  functions, missing README / tests / CI / lock file, committed `.env` ...). Findings have file, line, severity and a fix suggestion.
  Secret values are never echoed. Nothing in your repository is executed.
* **Conversation context.** Conversations are saved per repository; short follow-ups ("and how is it called?") inherit the previous
  topic, and the last `ASSISTANT_HISTORY_MESSAGES` messages are given to the model.
* **Feedback.** Helpful / Not helpful (with an optional comment) on every answer, stored with the message.
* **Optional LLM.** Works without one. With `LLM_ENABLED=true` (same settings as Sprint 4) the model writes the wording, but is told to use only
  the numbered excerpts; invented citation numbers are removed and only cited excerpts remain as references. Repository text is passed as
  data (the model is told not to follow instructions found in it) and the model's output is only displayed.
* Settings: `ASSISTANT_LLM`, `ASSISTANT_MAX_SNIPPETS`, `ASSISTANT_HISTORY_MESSAGES`, `ASSISTANT_MAX_CONVERSATIONS`; gateway limit `ASSISTANT_RATE_LIMIT`.
* Tests: `cd backend && pytest tests/test_assistant.py` (39 tests) and the browser check `python tests/ui_check_assistant.py`.

## Sprint 6 — Contribution journey
Sign in and open **Contributions** in the navigation. Save an issue from a recommendation or agent approval option, or enter a GitHub issue URL manually. Track status and PR URLs, view the last 100 status changes, and generate a profile-based learning plan. PR status is manually maintained, not synchronized with GitHub. Preparation hours are heuristic. Semantic recommendations are re-ranked within the returned candidate set by the latest personal helpful/not-helpful feedback (+5/-5); original match scores remain unchanged. Agent ranking is unchanged.

Sprint 5 hardening in this archive: best-effort prompt secret redaction, rejection of uncited LLM answers when snippets exist, and preservation of follow-up query context. These are not guarantees of confidentiality or factual grounding. Remaining audit items include multilingual parsing, retrieval quality, frontend request races and comprehensive security review.

Verification: Python application syntax compilation passed. Runtime tests require the dependencies in requirements.txt (including mongomock); frontend build requires npm install. Run `python -m pytest backend/tests -q` from the root and `npm ci && npm run build` in frontend. No live MongoDB or GitHub integration verification was performed for this archive.

### Sprint 7: Unified discovery

Sign in and open **Discover** (`/discover`). Enter a shared skills/interests/experience profile and select Semantic Search, Agentic AI, or Compare Mode. The existing recommendation and agent endpoints are reused; no new credentials are required. The agent runs in automatic read-only mode; use its detail page for controls and full evidence. Compare matches issue URLs, not scores; the agent investigates a narrower shortlist and may return different results. An optional goal applies only to the agent. Search history combines the existing user-scoped recent recommendation runs and agent runs; comparison pairs themselves are not persisted.

Validation: `cd frontend && node --test tests/discovery.test.js` (three pure-data tests passed). JSX syntax parsing and Python compilation passed. Full frontend build was blocked by unavailable cached npm dependencies; backend runtime and live GitHub/MongoDB integration were not verified. Run `npm ci && npm run build` in frontend and `python -m pytest backend/tests -q` from the project root before deployment. Existing Sprint 5 hardening items remain open.

## Sprint 8
See [deployment and verification guide](docs/SPRINT8.md) for Docker Compose, CI, security configuration, test limitations and demo steps.

# RepoLens - Progress Checklist (first 30% milestone)

Legend: [x] done and verified, [~] done but only partly verified, [ ] not started (planned for later phases)

## Implemented in this milestone
- [x] Project structure, requirements, `.env.example`, README
- [x] Frontend: responsive home page with profile form (chips for skills/interests, client-side validation)
- [x] Frontend: results cards (score ring, difficulty badge, reasons, skills to learn, score breakdown, GitHub link)
- [x] Frontend: filter by difficulty, sort by score / stars / recent
- [x] Frontend: per-issue thumbs up/down and general feedback form
- [x] Frontend: admin login and dashboard (stats, top skills, levels, recent searches, recent feedback)
- [x] Backend: FastAPI REST endpoints (health, recommendations, feedback, admin x3)
- [x] Backend: Pydantic validation and clean JSON error handling (422 / 429 / 502 / 503 / 401)
- [x] MongoDB code with pymongo: profiles, recommendation_runs, feedback, github_cache (TTL index)
- [~] MongoDB connectivity: code written; verified with mongomock and with the real driver against an unreachable server (503 path). **Not verified against a running MongoDB server in the build environment** - run `python scripts/check_db.py`
- [x] GitHub REST API: repository search (verified live), issue fetching, rate-limit and error handling, MongoDB cache
- [~] GitHub issue fetching live: unit-tested with fake responses; the live run was blocked because the build sandbox's shared unauthenticated GitHub quota was exhausted
- [x] Recommendation engine: skill / interest / difficulty / health / quality scoring, difficulty estimation, skills to learn
- [~] Optional LLM explanations: implemented, failure path tested; not tested with a real LLM provider
- [x] Automated tests: 42 pytest tests + 20 browser UI checks (see report)
- [x] Docs: data dictionary, use case, activity, ER and class diagrams, project report, presentation

## Planned for later phases (NOT done)
- [ ] User accounts and login (saved profiles, history page)
- [ ] GitHub OAuth, so searches use each user's own rate limit
- [ ] Better matching: TF-IDF / embeddings instead of keyword rules
- [ ] Learn from feedback to re-weight scores
- [ ] Pagination, bookmarks / "saved issues"
- [ ] Docker / deployment, HTTPS, proper admin authentication (hashed passwords, sessions)
- [ ] Larger test coverage (real MongoDB integration tests, GitHub contract tests)
- [ ] Accessibility audit and cross-browser testing (only Chromium tested)


## Sprint 2 - My Repositories (week 2)
- [x] My Repositories dashboard (`/repositories`) and repository detail page; link from header and dashboard
- [x] ZIP upload with validation (type, signature, size, entry count, zip-bomb, encryption, unsafe paths)
- [x] Safe extraction (traversal, symlinks, limits on bytes written, non-executable files, atomic swap)
- [x] GitHub import - read-only, GET only, SSRF-safe URL parsing, redirect host allow-list
- [x] Authorised private imports - encrypted OAuth connection or one-time personal access token
- [x] Language and framework detection (static analysis only)
- [x] Metadata in MongoDB (`repositories`, `repository_files`) with indexes
- [x] Status display (processing / ready / failed, failed-update notice), polling in the UI
- [x] Delete (files + file index + record; GitHub untouched) and re-upload / sync (atomic, old copy kept on failure)
- [x] Acceptance tests: isolation, deletion, GitHub untouched, never executed (mutation-checked)
- [~] Verified with mongomock and a live uvicorn + Express run; **not** verified against a real MongoDB server, real GitHub, or a real OAuth App in the build environment
- [ ] Known limits: uploads are spooled by the multipart parser before the size check (guarded early by Content-Length at the gateway and API); processing runs in-process background tasks (no queue)

## Sprint 2b - GitHub account integration (pull and push)
- [x] Sign in with GitHub connects the account (token stored encrypted; refreshed on each sign-in)
- [x] Pull: pick from "your GitHub repositories" (public/private/org), import and sync with the signed-in account - no token pasting
- [x] Push to GitHub: original repo, another of the user's repos, or a new repo; new-branch default, fast-forward only, explicit confirmation
- [x] Push guard rails: write-permission check, secrets never uploaded, no deletions unless asked, one operation at a time, failure leaves branch untouched
- [x] Requirement change: "original GitHub repository remains untouched" now means "untouched by import/sync/delete; changed only by an explicit push" (tests updated accordingly)
- [x] 209 backend tests (push protections mutation-checked); UI rendered and checked in headless Chromium
- [~] **Not verified against real GitHub**: the push logic is tested against an in-memory imitation of the Git Data API. Try it once on a throw-away repository first.

## Sprint 3 - Semantic Search Engine (week 3)
- [x] TF-IDF recommendation engine preserved: without embeddings the score blend is byte-for-byte the Sprint 1 one (tested against the old engine)
- [x] Sentence Transformers embeddings (default `all-MiniLM-L6-v2`, configurable) behind a small `Embedder` interface, plus an offline fallback
- [x] Code chunking: Python via `ast` (functions, classes, methods, module header, long-function parts); JS/TS, Java, Kotlin, C#, Go, Rust, Ruby, PHP by declaration patterns; other languages by line windows
- [x] Vector index per repository: FAISS (exact, inner product) with a numpy fallback; chunk metadata in MongoDB `code_chunks`; atomic index swap; stale builds discarded
- [x] Semantic code search `GET /api/search/code` with filters: repository, language, file (path / wildcard), kind
- [x] Issue recommendations: embedding similarity blended in (rules 60 / TF-IDF 20 / semantic 20) + "related code in your repositories" (metadata only)
- [x] UI: `/search` page, search-index card on the repository page (status, re-index), related code on issue cards
- [x] 52 new backend tests (261 total); key protections mutation-checked (ownership, symlinks, stale build, deletion, filters)
- [~] **Not verified with the real Sentence-Transformers model** (no model download possible in the build sandbox): tests use a deterministic concept-based stand-in. Try the example query on your own repositories and tune `SEARCH_MIN_SCORE`
- [~] Frontend compiles (`vite build`) but was not exercised in a browser this sprint; MongoDB real-server run not done
- [ ] Known limits: exact (flat) search, fine to ~20,000 chunks per repository; indexing runs in-process; Python is parsed with `ast`, other languages with regexes (labels only)

## Sprint 4 - Agentic AI Engine (weeks 4-5)
- [x] LangGraph integrated: one `StateGraph` with a typed shared state (`agents/state.py`), compiled in `agents/graph.py`; generated diagram in `docs/agent_graph.md`
- [x] Five agents: Discovery, Repository Analysis, Issue Investigation (shortlist + deep dive), Skill Gap, Contribution Planning
- [x] GitHub tools (read-only, request budget) and repository tools (your own repositories, Sprint 3 code search, on-the-fly ranking of fetched files)
- [x] Conditional routing: 9 route functions (no results -> broaden, unsuitable repo, blocked issue, too-hard issue, revision loop ...)
- [x] Retries and error handling: LangGraph `RetryPolicy` for transient errors; rate limit / 404 / budget stop cleanly; Retry resumes from the checkpoint
- [x] Persisted workflow state: custom MongoDB checkpointer (works with mongomock); restart recovery
- [x] Human approval checkpoints: repository, issue, plan (approve / revise with feedback / reject); decisions validated on the server
- [x] API `/api/agent/*`, UI `/agent` and `/agent/<id>` (polling, approvals, results, copy buttons), gateway rate limits
- [x] 45 new backend tests (306 total) + 1 gateway test; 15 protections mutation-checked; UI driven end to end in headless Chromium (no JS errors)
- [~] **Not verified**: a full run against the REAL GitHub API (only discovery was reached; the sandbox's shared unauthenticated quota ran out - the real rate-limit path worked). Run `GITHUB_TOKEN=... ` and try it
- [~] **Not verified**: the optional LLM path with a real model (tested with a fake); real Sentence-Transformers model (see Sprint 3)
- [ ] Known limits: heuristics (file picking, clarity score, skill matching) are rules, not learned; remote code ranking reads at most 6 files; runs execute inside the web process (no job queue)



## Sprint 5 - AI Repository Assistant (week 6)
- [x] Repository-specific chat page (`/repositories/<id>/assistant`): conversations list, suggestions, answers with file references, findings table, task list, mobile layout
- [x] Codebase question answering grounded in retrieved code: semantic index when available, keyword scan otherwise; named functions / files looked up exactly
- [x] File references (path + line range) on every answer; references are only snippets that were really retrieved (tested against the file list)
- [x] Explain functions and classes (facts from the code: parameters, calls, raises, docstring) and files
- [x] Bugs, code smells, security findings: static review engine with 30 rules, file + line + suggestion; secrets never echoed
- [x] Improvement suggestions (code and project level, framework tips) and "which files to modify" ranking
- [x] Development task generation (from findings, or for a feature) with priority, effort, files, acceptance; copy as checklist
- [x] Conversation context: saved conversations, follow-up resolution, history passed to the optional LLM
- [x] Feedback on answers (helpful / not helpful + comment) stored per message
- [x] Safety: user-scoped everywhere (other users get 404), repository deletion removes conversations, safe file reader (no symlinks / escapes), LLM output only displayed, gateway rate limit
- [x] 39 new backend tests (345 total) + 1 gateway test (13) + 11 browser checks in headless Chromium (no JS errors)
- [~] **Not verified**: a real LLM provider (tested with a fake model) and the real Sentence-Transformers model (offline embedder used in tests); real MongoDB server (mongomock)
- [ ] Known limits: the review is pattern-based (it can miss problems and can flag harmless code); answers without an LLM quote and describe code rather than reason across files; no streaming responses; conversations are capped (200 messages, 30 per repository)

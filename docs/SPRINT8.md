# Sprint 8 — deployment and verification

## Local container demonstration
Copy `.env.example` to `.env`, set unique JWT_SECRET and ADMIN_KEY (generate each with `python -c "import secrets; print(secrets.token_urlsafe(48))"`), then run `docker compose up --build -d`. Open http://localhost:3000. Use `docker compose ps` and `docker compose logs backend gateway` for diagnosis. `docker compose down` preserves both volumes; `down -v` destroys stored data. MongoDB and the backend are not published to the host. The bundled MongoDB is for local development, without authentication.

## Production checklist
Use an authenticated managed MongoDB with TLS, set COMPOSE_MONGO_URI to its connection string (or deploy the backend image separately with MONGO_URI). Do not expose the bundled development MongoDB. Set PRODUCTION=true, COOKIE_SECURE=true, explicit HTTPS CORS_ORIGINS, stable JWT_SECRET, ADMIN_KEY and TOKEN_ENCRYPTION_KEY. Configure GitHub OAuth callback URLs for the public HTTPS origin; use least-privilege GitHub scopes. Configure optional LLM credentials only if needed; external LLM use may transmit repository excerpts despite basic redaction. Keep secrets out of Git and image layers. Put a TLS reverse proxy in front of the gateway, enforce request-body limits including chunked requests, configure trusted proxy/IP handling and distributed rate limiting if scaling. Keep one backend instance until shared storage and job coordination are validated. Back up MongoDB and repository volumes together and test restoration. Do not expose FastAPI directly. Use `/api/ready` for database readiness. Review dependency vulnerabilities and configure monitoring before public launch.

## CI and tests
GitHub Actions runs backend tests, a real MongoDB index/uniqueness smoke test, frontend tests/build, gateway tests and Docker image builds. This is continuous integration, not automatic deployment; choose a hosting provider and configure credentials before adding deployment jobs. Existing tests cover OAuth mocks, API quota errors, ownership, ZIP traversal and deletion. New tests cover portable ZIP names and readiness. Run `python -m pytest backend/tests -q`, `cd frontend && node --test tests/*.test.js`, and `cd server && npm ci && npm test` in separate shells. Real Mongo smoke: set TEST_MONGO_URI and run `python scripts/integration_mongo.py` from root.

## Demonstration sequence
1. Register and sign in; optionally connect GitHub.
2. Upload a small non-sensitive ZIP; inspect repository analysis and code search.
3. Ask the assistant about architecture, then a follow-up; inspect references and submit feedback.
4. Discover issues in semantic, agentic and compare modes; inspect evidence and history.
5. Save an issue, generate a roadmap, update contribution status and record a PR URL.
6. Delete the uploaded repository and verify it disappears. Show readiness and CI results.

## Verification status
Python compilation, gateway JavaScript syntax and three frontend discovery unit tests passed locally. Backend pytest is blocked by missing mongomock; Docker is unavailable in the authoring environment. Live MongoDB, OAuth, GitHub API, full frontend build, gateway runtime and deployed end-to-end flows remain unverified. CI configuration is supplied but has not run remotely. Existing Sprint 5 advanced retrieval, multi-language explanations and frontend race-condition hardening remain open. No public deployment was performed. This is a deployment candidate, not a production certification.

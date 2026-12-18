# Data Dictionary - RepoLens

Database: **MongoDB**, database name `repolens` (setting `MONGO_DB_NAME`). Collections are created automatically on first insert; indexes are created at server start (`database.create_indexes()`).

## Collection 0: `users` (Sprint 1)
One document per account. A user may have a password, a GitHub identity, or both fields absent as described.

| Field | Type | Required | Constraints / description |
|---|---|---|---|
| `_id` | ObjectId | auto | Primary key |
| `email` | string | no | lower-case, unique (sparse index). Absent for a GitHub user with no verified e-mail |
| `password_hash` | string | no | `scrypt$N$r$p$salt$hash`; absent for GitHub-only users; never sent to the browser |
| `name` | string | yes | 2-60 chars |
| `experience_level` | string | yes | `beginner` (default), `intermediate`, `advanced` |
| `skills` | array of string | yes | 0-10 items, normalised like `profiles.skills` (can be empty until the user fills the profile) |
| `interests` | array of string | yes | 0-5 items |
| `bio` | string | yes | up to 300 chars, may be empty |
| `github_id` | int | no | GitHub numeric id, unique (sparse index) |
| `github_login`, `avatar_url` | string | no | from GitHub |
| `token_version` | int | yes | starts at 0, +1 on password change; JWTs carrying an older value are rejected |
| `created_at`, `updated_at`, `last_login_at` | datetime (UTC) | auto | |

Indexes: `email` (unique, sparse), `github_id` (unique, sparse).

## Collection 1: `profiles`
One document per submitted user profile (each search creates a new profile document - a snapshot of the skills used for that search - stamped with the owner's `user_id`).

| Field | Type | Required | Constraints / description |
|---|---|---|---|
| `_id` | ObjectId | auto | Primary key |
| `user_id` | ObjectId | no | Foreign key -> `users._id` (absent on records made before accounts existed) |
| `name` | string | yes | 2-60 chars; letters, digits, space, `. ' -` |
| `experience_level` | string | yes | one of `beginner`, `intermediate`, `advanced` |
| `skills` | array of string | yes | 1-10 items; each 1-30 chars from `a-z 0-9 + # . / _ -` and space; lower-cased, aliases mapped (`js` -> `javascript`), duplicates removed |
| `interests` | array of string | no | 0-5 items, same character rules, lower-cased |
| `created_at` | datetime (UTC) | auto | time of submission |

Indexes: `created_at` (descending), `user_id`.

## Collection 2: `recommendation_runs`
One document per search. The ranked results are **embedded** as an array.

| Field | Type | Description |
|---|---|---|
| `_id` | ObjectId | Primary key (returned to the browser as `run_id`) |
| `user_id` | ObjectId | Foreign key -> `users._id`; every read of a run is filtered by it |
| `profile_id` | ObjectId | Foreign key -> `profiles._id` |
| `summary` | object | `top_score`, `top_title`, `top_repo` - a small preview for the dashboard list |
| `created_at` | datetime (UTC) | time of the search |
| `meta` | object | `repos_searched`, `issues_considered`, `returned`, `github_calls`, `cache_hits`, `llm_used` (all numbers, `llm_used` boolean) |
| `recommendations` | array of object | up to 20 recommendation objects (table below), sorted by `match_score` descending |

Indexes: `profile_id`, `created_at` (descending), (`user_id`, `created_at` descending).

### Embedded object: recommendation
| Field | Type | Description |
|---|---|---|
| `issue_title` | string | GitHub issue title |
| `issue_url` | string | `https://github.com/...` link to the issue |
| `issue_number` | int | issue number in the repository |
| `repo_full_name` | string | e.g. `owner/repo` |
| `repo_url` | string | repository link |
| `repo_description` | string | repository description (may be empty) |
| `repo_language` | string | main language reported by GitHub (may be empty) |
| `repo_stars` | int | star count |
| `labels` | array of string | GitHub labels on the issue |
| `comments` | int | number of comments |
| `issue_updated_at` | string (ISO 8601) | last update time from GitHub |
| `days_since_update` | int | days since last update at search time |
| `match_score` | number | 0-100, one decimal |
| `score_breakdown` | object | `skill_match` (max 40), `interest_match` (20), `difficulty_fit` (25), `repo_health` (10), `issue_quality` (5) |
| `difficulty` | string | `Beginner`, `Intermediate` or `Advanced` (estimated) |
| `skills_to_learn` | array of string | up to 4 technologies found in the issue/repo that the user did not list |
| `reasons` | array of string | human-readable explanation of the score |
| `ai_summary` | string or null | optional LLM text (top 3 only, null otherwise) |

## Collection 3: `feedback`
| Field | Type | Required | Constraints / description |
|---|---|---|---|
| `_id` | ObjectId | auto | Primary key |
| `user_id` | ObjectId | yes (new records) | Foreign key -> `users._id` |
| `profile_id` | ObjectId or null | no | Foreign key -> `profiles._id` (must belong to the same user) |
| `run_id` | ObjectId or null | no | Foreign key -> `recommendation_runs._id` |
| `issue_url` | string or null | no | must start with `https://github.com/`; logical link to a recommendation, not an enforced key |
| `rating` | int or null | no | 1-5 |
| `helpful` | boolean or null | no | `true` = thumbs up, `false` = thumbs down |
| `comment` | string | no | up to 500 chars (empty string if none) |
| `created_at` | datetime (UTC) | auto | submission time |

At least one of `rating`, `helpful`, `comment` must be present. Indexes: `created_at` (descending), `issue_url`.

## Collection 4: `github_cache`
Stores raw (slimmed) GitHub API responses so repeated searches do not use up the rate limit.

| Field | Type | Description |
|---|---|---|
| `_id` | string | SHA-1 hash of the request path + parameters |
| `data` | object or array | slimmed GitHub response |
| `created_at` | datetime (UTC) | when cached |
| `expires_at` | datetime (UTC) | `created_at` + `CACHE_TTL_MINUTES` (default 60). **TTL index** (`expireAfterSeconds=0`): MongoDB deletes expired documents automatically |

## Relationships
* `profiles` 1 : 0..* `recommendation_runs` (via `profile_id`)
* `recommendation_runs` 1 : 0..20 recommendation (embedded array)
* `profiles` 0..1 : 0..* `feedback`; `recommendation_runs` 0..1 : 0..* `feedback`
* `github_cache` is independent.

## Not stored in the database
* Admin credentials: a single `ADMIN_KEY` environment setting (no admin collection yet).
* Passwords / user accounts: not implemented in this milestone.


## Sprint 2 collections

### repositories
`_id`, `user_id` (owner; every query filters on it), `name`, `source` (`zip`|`github`), `status` (`processing`|`ready`|`failed`|`deleting`),
`operation`, `status_message`, `last_error{message,at}`, `version`, `github{owner,repo,full_name,full_name_lower,url,branch,default_branch,private,description,stars,commit_sha,access}`
(no tokens), `primary_language`, `languages[{name,files,bytes,percent}]`, `frameworks[{name,kind,evidence[]}]`, `manifests[]`,
`stats{file_count,total_bytes,archive_bytes,skipped[{reason,count}],stripped_root}`, `created_at`, `updated_at`, `last_synced_at`.

### repository_files
`_id`, `repo_id`, `user_id`, `path`, `size`, `language`. Deleted together with the repository.

### users (new optional field)
`github_connection{token_enc (Fernet-encrypted), login, scopes, connected_at}` - never returned by any API.

### code_chunks  (Sprint 3)
One document per searchable piece of code (function, method, class, module header or snippet) of a repository.

| Field | Type | Meaning |
|---|---|---|
| repo_id, user_id | ObjectId | owning repository and user (every query filters on both) |
| generation | string | id of the index build this chunk belongs to; old generations are deleted after a rebuild |
| chunk_id | int | position of the chunk's vector in the repository's vector index |
| path, language, kind, name, qualified_name | string | where it is and what it is (`kind`: function, method, class, module, snippet) |
| signature, docstring | string | first signature line; docstring (max 500 chars) |
| start_line, end_line | int | 1-based line range in the file |
| code, truncated | string, bool | the stored text (max 6000 chars) and whether it was cut |

### repositories.semantic  (Sprint 3)
`{status: indexing|ready|failed, message, backend, model, dim, format, generation, chunks, files, indexed_version, indexed_at, skipped[{reason,count}], capped, at}`.
The vectors are NOT in MongoDB: they are in `<REPO_STORAGE_DIR>/<user>/<repo>/semantic/` (`index.faiss` or `vectors.npy` + `meta.json`), deleted with the repository.

### recommendation_runs.recommendations[]  (Sprint 3 additions)
`semantic_similarity` (0-1 or null) and `related_code[]` (`repo_id, repo_name, path, kind, qualified_name, start_line, end_line, score` - never the code itself).

### agent_runs  (Sprint 4)
One document per agent run (what the API lists). The full workflow state is in the checkpoints below.

| Field | Meaning |
|---|---|
| user_id | owner (every query filters on it) |
| goal, mode | free text (max 300) and `interactive` / `auto` |
| profile | skills / interests / level used for this run (copied at start) |
| status | queued, running, awaiting_approval, completed, no_results, rejected, cancelled, failed |
| stage, outcome | current step; final outcome |
| pending | the open approval question: `{checkpoint, message, options[], allowed[]}` |
| error | `{message, kind (rate_limit, github, not_found, budget, restart, internal), retryable}` |
| summary | repository, issue number/title, plan title (for the run list) |

### agent_checkpoints, agent_checkpoint_blobs, agent_checkpoint_writes  (Sprint 4)
LangGraph persistence (`thread_id` = the run id): one document per checkpoint, the channel values (the shared state), and pending
writes (this is how a waiting approval is remembered). Deleting a run deletes its checkpoints. Contents are public GitHub data plus
the user's decisions; no tokens are stored in the state.



## assistant_conversations (Sprint 5)
One document per chat about one repository; messages are embedded. Always queried with `user_id`. Deleted with its repository.

| Field | Type | Meaning |
|---|---|---|
| `_id` | ObjectId | conversation id |
| `user_id`, `repo_id` | ObjectId | owner and repository |
| `title` | string | first question, max 60 characters |
| `messages[]` | array | `{id, role (user/assistant), content, created_at}`; assistant messages also hold `intent`, `references[{n, path, start_line, end_line, name, kind}]`, `findings[]`, `tasks[]`, `retrieval{mode, snippets, note}`, `grounded`, `llm`, `feedback{rating, comment, at}` or null |
| `message_count` | int | number of messages |
| `focus` | object | `{last_query, paths[]}` used to resolve follow-up questions |
| `created_at`, `updated_at` | datetime | |

Index: `(user_id, repo_id, updated_at desc)`.

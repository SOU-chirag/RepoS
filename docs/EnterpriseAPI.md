
## 9 · New organization
GET /api/orgs lists memberships. POST /api/orgs creates with value. GET /api/orgs/{org} returns overview.

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Create and switch workspaces from Enterprise.

## 10 · Employees
POST /api/orgs/{org}/employees with JSON {'value': 'Account email (optional for list)', 'target': '', 'option': 'Action |list|admin|developer|viewer|remove'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Owner manages existing accounts by email. Admins can manage developers and viewers. Removal revokes shares.

## 11 · Repositories
POST /api/orgs/{org}/repos with JSON {'value': 'Personal GitHub import ID (optional for list)', 'target': '', 'option': 'Action |list|share|revoke'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. First import via My repositories. Sharing publishes the ready GitHub snapshot to every member for analysis. Revoke before updating. Version changes invalidate access.

## 12 · Ask code
POST /api/orgs/{org}/ask with JSON {'value': 'Question', 'target': 'Shared repository ID'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Ranks bounded excerpts by query terms. Answers are private to the requester. Enable ENTERPRISE_AI=true and LLM_ENABLED only with an approved provider. Selected code leaves the server.

GET /api/orgs/{org}/answers returns the latest 30 personal AI outputs for currently shared repository IDs.

## 13 · Onboarding
POST /api/orgs/{org}/onboard with JSON {'value': 'Role and experience', 'target': 'Shared repository ID'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Generates a role-specific reading order, setup checklist and first change. Stores the start date and version per repository.

## 14 · PR review
POST /api/orgs/{org}/review with JSON {'value': 'Pull request number', 'target': 'Shared repository ID'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Uses your connected GitHub identity to read the first 30 changed files. Reviews up to 16,000 patch characters. No GitHub writes.

## 15 · Impact
POST /api/orgs/{org}/impact with JSON {'value': 'Changed file path', 'target': 'Shared repository ID'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Builds a bounded import graph for Python and relative JavaScript or TypeScript imports. Traverses reverse edges and saves the latest result.

Task creation needs title and member ID from Employees. Status changes use the task ID as value. Reassign with task ID and new member ID.

## 16 · Tasks
POST /api/orgs/{org}/tasks with JSON {'value': 'Title or task ID (optional for list)', 'target': 'Employee ID (optional for status/list)', 'option': 'Action |list|create|reassign|open|in progress|done'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Developers and managers create work. Assignees or managers update status. Managers can reassign work.

## 17 · Knowledge
POST /api/orgs/{org}/kb with JSON {'value': 'Content or search phrase (optional for list)', 'target': 'Title (optional for list or search)', 'option': 'Action |list|search|publish|delete'}; roles all members

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Searches literal text in organization articles. Authors and managers may revise by title. Only managers can delete.

## 18 · DevOps
POST /api/orgs/{org}/devops with JSON {'value': 'Deployment question or sanitized log', 'target': 'Shared repository ID'}; roles ['owner', 'admin', 'developer']

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Reads tracked deployment configuration. Generates a diagnostic plan with verification and rollback steps. Executes no commands.

## 19 · Security
POST /api/orgs/{org}/security with JSON {'value': 'Actor ID (optional)'}; roles ['owner', 'admin']

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Manager dashboard shows recent activity, denied access, membership and share counts. Records dashboard reads without storing request bodies.

## 20 · Operations
POST /api/orgs/{org}/operations with JSON {}; roles ['owner', 'admin']

Login cookie required. Send X-RepoLens: workspace on writes. 403 for forbidden role, 404 for unavailable organization, 422 for invalid fields. Managers can record tenant counts and monitor AI configuration. Mongo indexes cover scoped timelines. AWS artifacts are under deploy and docs/AWS.md.

## Workflow example
After signing in, send the session cookie and X-RepoLens: workspace header with Content-Type: application/json.
1. POST /api/orgs with {"value":"Engineering"} returns {"id":"..."}.
2. POST /api/orgs/{org}/employees with {"value":"employee@example.org","option":"developer"} returns the roster. Verify the registered identity independently before granting access.
3. POST /api/orgs/{org}/repos with {"value":"<your imported GitHub ID>","option":"share"} returns visible shares.
4. POST /api/orgs/{org}/ask with {"target":"<shared ID>","value":"Where is routing configured?"}. Disabled or unavailable AI returns 503.
5. GET /api/orgs/{org}/answers filters by the caller and current version. POST /api/orgs/{org}/operations accepts {}.
6. POST /api/orgs/{org}/employees with option remove revokes that membership and its repository links.
Lists are bounded to 100 tasks, 40 articles, 30 answers and 100 recent audit events. Search terms for articles have a 100-character maximum.

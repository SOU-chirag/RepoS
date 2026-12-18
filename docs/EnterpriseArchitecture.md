
## Sprint 9 · New organization
Create and switch workspaces from Enterprise. Authorization reads organizations.members on every request. Access failures go to events. Organization IDs are random UUIDs. Existing personal collections remain separate.

## Sprint 10 · Employees
Owner manages existing accounts by email. Admins can manage developers and viewers. Removal revokes shares. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 11 · Repositories
First import via My repositories. Sharing publishes the ready GitHub snapshot to every member for analysis. Revoke before updating. Version changes invalidate access. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 12 · Ask code
Ranks bounded excerpts by query terms. Answers are private to the requester. Enable ENTERPRISE_AI=true and LLM_ENABLED only with an approved provider. Selected code leaves the server. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 13 · Onboarding
Generates a role-specific reading order, setup checklist and first change. Stores the start date and version per repository. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 14 · PR review
Uses your connected GitHub identity to read the first 30 changed files. Reviews up to 16,000 patch characters. No GitHub writes. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 15 · Impact
Builds a bounded import graph for Python and relative JavaScript or TypeScript imports. Traverses reverse edges and saves the latest result. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 16 · Tasks
Developers and managers create work. Assignees or managers update status. Managers can reassign work. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 17 · Knowledge
Searches literal text in organization articles. Authors and managers may revise by title. Only managers can delete. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 18 · DevOps
Reads tracked deployment configuration. Generates a diagnostic plan with verification and rollback steps. Executes no commands. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 19 · Security
Manager dashboard shows recent activity, denied access, membership and share counts. Records dashboard reads without storing request bodies. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Sprint 20 · Operations
Managers can record tenant counts and monitor AI configuration. Mongo indexes cover scoped timelines. AWS artifacts are under deploy and docs/AWS.md. Authorization reads organizations.members on every request. Access failures go to events. See backend/app/enterprise.py for persistence and validation.

## Trust boundaries
Every organization action resolves the authenticated user from the existing signed session. Members are keyed by server-issued MongoDB IDs. Organization documents embed role and sharing maps to allow one atomic role/removal update. A share references the owner, repository ID and ready version. The existing owner-only routes still control GitHub credentials and imports. Analysis uses read-only files from the existing repository store. The AI history query matches both version and caller. Sync or revocation prevents further access through that share. Already delivered responses cannot be recalled.

The UI and gateway send no model credentials. Enterprise inference requires explicit server opt-in. Data minimization uses file filters and pattern-based redaction, which cannot guarantee elimination of secrets. Only enable providers authorized to receive the selected code. The graph uses paths, never imports executable project modules. Security events are separate writes and are not tamper-proof. A service interruption or simultaneous updates can leave inconsistent events. The app uses application-level authorization, not physical database separation.

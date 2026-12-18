# Agent workflow graph (Sprint 4)

Generated from the compiled LangGraph (`build_graph(...).get_graph().draw_mermaid()`), so it always matches the code.
Solid arrows are fixed steps, dotted arrows are conditional routes (`route_*` functions in `backend/app/agents/graph.py`).
The three `approve_*` nodes pause the run until a human answers.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	discovery(discovery)
	repository_analysis(repository_analysis)
	issue_shortlist(issue_shortlist)
	issue_investigation(issue_investigation)
	skill_gap(skill_gap)
	contribution_planner(contribution_planner)
	approve_repository(approve_repository)
	approve_issue(approve_issue)
	approve_plan(approve_plan)
	finalize(finalize)
	__end__([<p>__end__</p>]):::last
	__start__ --> discovery;
	approve_issue -.-> approve_repository;
	approve_issue -.-> discovery;
	approve_issue -.-> finalize;
	approve_issue -.-> issue_investigation;
	approve_plan -.-> contribution_planner;
	approve_plan -.-> finalize;
	approve_repository -.-> discovery;
	approve_repository -.-> finalize;
	approve_repository -.-> repository_analysis;
	contribution_planner --> approve_plan;
	discovery -.-> approve_repository;
	discovery -.-> finalize;
	issue_investigation -.-> issue_shortlist;
	issue_investigation -.-> skill_gap;
	issue_shortlist -.-> approve_issue;
	issue_shortlist -.-> approve_repository;
	issue_shortlist -.-> discovery;
	issue_shortlist -.-> finalize;
	repository_analysis -.-> approve_repository;
	repository_analysis -.-> discovery;
	repository_analysis -.-> finalize;
	repository_analysis -.-> issue_shortlist;
	skill_gap -.-> contribution_planner;
	skill_gap -.-> issue_shortlist;
	finalize --> __end__;
	approve_issue -.-> approve_issue;
	discovery -.-> discovery;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```

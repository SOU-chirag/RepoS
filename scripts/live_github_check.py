"""Quick manual check of the GitHub integration + recommender (real network calls, no database).

Usage (from the project root):
    python scripts/live_github_check.py
    python scripts/live_github_check.py python,django beginner "web development"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import settings                      # noqa: E402
from app.github_client import GitHubClient, GitHubError   # noqa: E402
from app.recommender import Recommender              # noqa: E402
from app.schemas import ProfileInput                 # noqa: E402

skills = (sys.argv[1] if len(sys.argv) > 1 else "python,django").split(",")
level = sys.argv[2] if len(sys.argv) > 2 else "beginner"
interests = [sys.argv[3]] if len(sys.argv) > 3 else ["web development"]

profile = ProfileInput(name="Demo User", experience_level=level, skills=skills, interests=interests).model_dump()
print("Profile:", profile)
client = GitHubClient(token=settings.GITHUB_TOKEN)
try:
    repos, issues = client.find_candidates(profile, max_repos=settings.MAX_REPOS)
except GitHubError as exc:
    sys.exit(f"GitHub error: {exc}")

print(f"\nGitHub calls: {client.api_calls} | repos: {len(repos)} | open issues fetched: {len(issues)}")
for r in repos:
    print(f"  repo {r['full_name']}  ({r['language']}, {r['stars']} stars)")
recs = Recommender().recommend(profile, issues, limit=8)
print("\nTop recommendations:")
for i, r in enumerate(recs, 1):
    print(f"{i}. [{r['match_score']:5.1f}] {r['difficulty']:<12} {r['repo_full_name']}#{r['issue_number']}  {r['issue_title'][:70]}")
    print(f"      learn: {', '.join(r['skills_to_learn']) or '-'} | {r['reasons'][0]}")

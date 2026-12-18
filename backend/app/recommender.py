"""Rule-based + scikit-learn recommendation engine. No AI API needed.

Every issue gets a score from 0 to 100 made of five parts (see WEIGHTS):
  skill_match     - does the repo/issue use the technologies the user knows?
  interest_match  - does it relate to the user's interests?
  difficulty_fit  - is the estimated difficulty close to the user's experience level?
  repo_health     - is the project popular (stars) and recently active?
  issue_quality   - is it beginner-friendly labelled, well described, not heavily discussed?

The skill_match and interest_match parts blend the keyword rules with a scikit-learn TF-IDF
cosine similarity between the user's profile text and each issue's text (see TextSimilarity).
If scikit-learn is not installed the engine silently falls back to the pure rule-based scores.

Sprint 3 adds an OPTIONAL third text signal - sentence-embedding similarity (SemanticSimilarity, Sentence Transformers).
The TF-IDF part is kept as it was: without embeddings the blend is exactly rules 70% + TF-IDF 30%; with embeddings it
becomes rules 60% + TF-IDF 20% + semantic 20%.
"""
import math
import re
from collections import Counter
from datetime import datetime, timezone

try:                                            # scikit-learn is used for the TF-IDF similarity part
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    SKLEARN_AVAILABLE = True
except ImportError:                             # pragma: no cover - fallback keeps the app usable
    SKLEARN_AVAILABLE = False

from .skills_data import (BEGINNER_LABELS, DOC_LABELS, FEATURE_LABELS, FRIENDLY_LABELS, HARD_LABELS,
                          INTEREST_KEYWORDS, LANGUAGE_SKILLS, LEVEL_NAMES, LEVELS, TECH_KEYWORDS)

WEIGHTS = {"skill_match": 40, "interest_match": 20, "difficulty_fit": 25, "repo_health": 10, "issue_quality": 5}
DIFFICULTY_FIT = {0: 1.0, 1: 0.5, 2: 0.0}       # distance between user level and issue level -> fit


def word_regex(keywords):
    """Regex matching any keyword as a whole word (so 'java' does not match 'javascript')."""
    parts = [re.escape(k) for k in keywords]
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])")


TECH_PATTERNS = {tech: word_regex(words) for tech, words in TECH_KEYWORDS.items()}


def keyword_hit(keywords, text) -> bool:
    return word_regex(keywords).search(text) is not None


def issue_text(issue: dict) -> str:
    """One lower-case text blob used for keyword matching."""
    repo = issue["repo"]
    parts = [issue["title"], issue.get("body", "")[:2000], " ".join(issue.get("labels", [])),
             repo.get("description", ""), " ".join(repo.get("topics", [])), repo.get("language", "")]
    return " ".join(parts).lower()


def days_since(iso_time: str) -> int:
    t = datetime.fromisoformat(iso_time.replace("Z", "+00:00"))
    return max(0, (datetime.now(timezone.utc) - t).days)


RULE_WEIGHT, TFIDF_WEIGHT = 0.7, 0.3            # blend of keyword rules vs TF-IDF similarity
# Blend when embeddings are available too (Sprint 3). The three weights add up to 1.
RULE_WEIGHT_SEM, TFIDF_WEIGHT_SEM, SEMANTIC_WEIGHT = 0.6, 0.2, 0.2


def profile_text(profile: dict) -> str:
    """The user's skills and interests as one lower-case text (interest phrases expanded with keywords)."""
    parts = list(profile.get("skills", []))
    for interest in profile.get("interests", []):
        parts.append(interest)
        parts.extend(INTEREST_KEYWORDS.get(interest, []))
    for skill in profile.get("skills", []):
        parts.extend(TECH_KEYWORDS.get(skill, []))
    return " ".join(parts).lower()


class TextSimilarity:
    """TF-IDF + cosine similarity (scikit-learn) between the user profile and every candidate issue.

    The vectoriser is fitted on the issue texts of ONE search, so words that appear in every issue
    (e.g. 'bug', 'fix') get a low weight and rarer, more specific words count more.
    Returns one value in 0.0-1.0 per issue, in the same order as `issues`.
    """

    def scores(self, profile: dict, issues: list) -> list:
        if not issues:
            return [0.0] * len(issues)
        query = profile_text(profile)
        if not query.strip():
            return [0.0] * len(issues)
        docs = [issue_text(i) for i in issues]
        if not SKLEARN_AVAILABLE:
            # Portable smoothed IDF and sublinear term frequency for small offline installations.
            import math, re
            from collections import Counter
            counts = [Counter(re.findall(r"(?u)\b[\w+#.]*\w[\w+#]*\b",s.lower())) for s in docs+[query]]
            df = Counter(word for row in counts for word in row)
            def unit(row):
                weights = {w:(1+math.log(n))*(1+math.log((len(counts)+1)/(df[w]+1))) for w,n in row.items()}
                length = math.sqrt(sum(x*x for x in weights.values())) or 1
                return {w:x/length for w,x in weights.items()}
            q = unit(counts[-1])
            values = [sum(q.get(w,0)*x for w,x in unit(row).items()) for row in counts[:-1]]
            best = max(values,default=0) or 1
            return [v/best for v in values]
        try:
            vectorizer = TfidfVectorizer(stop_words="english", token_pattern=r"(?u)\b[\w\+#\.]*\w[\w\+#]*\b",
                                         sublinear_tf=True)
            matrix = vectorizer.fit_transform(docs + [query])
        except ValueError:                       # empty vocabulary (e.g. only stop words)
            return [0.0] * len(issues)
        sims = cosine_similarity(matrix[-1], matrix[:-1]).ravel()
        top = float(sims.max()) if len(sims) else 0.0
        if top <= 0:
            return [0.0] * len(issues)
        return [float(x) / top for x in sims]    # best issue of this search = 1.0, others relative to it


def profile_sentence(profile: dict) -> str:
    """The profile as a natural sentence (embedding models read sentences better than keyword lists)."""
    skills = ", ".join(profile.get("skills", [])) or "programming"
    text = f"A {profile.get('experience_level', 'beginner')} developer who knows {skills}"
    if profile.get("interests"):
        text += " and is interested in " + ", ".join(profile["interests"])
    return text + "."


def issue_sentence(issue: dict) -> str:
    repo = issue["repo"]
    parts = [issue["title"], repo.get("description", ""), " ".join(issue.get("labels", [])), issue.get("body", "")[:600]]
    return ". ".join(p for p in parts if p)


class SemanticSimilarity:
    """Cosine similarity between sentence embeddings of the user profile and every candidate issue.

    `embedder` is anything with `encode(list_of_texts) -> unit-length float32 matrix` (see semantic/embeddings.py).
    Like TextSimilarity the result is scaled so the best issue of this search is 1.0. Any failure (model missing, no
    internet for the first download ...) returns None, and the engine carries on with TF-IDF + rules only.
    """
    _cache: dict = {}
    _CACHE_MAX = 2000

    def __init__(self, embedder):
        self.embedder = embedder

    def _vectors(self, texts: list):
        key = lambda t: (self.embedder.model, t)                         # noqa: E731
        missing = [t for t in dict.fromkeys(texts) if key(t) not in self._cache]
        if missing:
            for text, vec in zip(missing, self.embedder.encode(missing)):
                if len(self._cache) >= self._CACHE_MAX:
                    self._cache.pop(next(iter(self._cache)))
                self._cache[key(text)] = vec
        return [self._cache[key(t)] for t in texts]

    def scores(self, profile: dict, issues: list):
        if not issues:
            return []
        try:
            vectors = self._vectors([profile_sentence(profile)] + [issue_sentence(i) for i in issues])
        except Exception:                                                 # never let embeddings break a search
            import logging
            logging.getLogger("repolens.semantic").exception("Semantic similarity failed; using TF-IDF and rules only")
            return None
        query, matrix = vectors[0], vectors[1:]
        sims = [max(0.0, float(sum(a * b for a, b in zip(query, row)))) for row in matrix]
        top = max(sims) if sims else 0.0
        if top <= 0:
            return [0.0] * len(issues)
        return [s / top for s in sims]


class Recommender:
    # ---------- difficulty ----------
    def estimate_difficulty(self, issue: dict) -> str:
        """Beginner / Intermediate / Advanced from labels, title words, description length and discussion."""
        points = 0
        labels = [l.lower() for l in issue.get("labels", [])]
        title = issue["title"].lower()
        body_len = len(issue.get("body", ""))

        def has(words):
            return any(w in l for l in labels for w in words)

        if has(BEGINNER_LABELS):
            points -= 3
        if has(DOC_LABELS) or re.search(r"\b(typo|readme|docs?)\b", title):
            points -= 1
        if has(HARD_LABELS):
            points += 3
        if has(FEATURE_LABELS):
            points += 1
        if re.search(r"\b(refactor|rewrite|architecture|performance|concurrency)\b", title):
            points += 2
        if body_len > 1500:
            points += 1
        if issue.get("comments", 0) >= 8:
            points += 1

        if points <= -1:
            return "Beginner"
        if points >= 3:
            return "Advanced"
        return "Intermediate"

    # ---------- skills ----------
    def technologies_in(self, text: str) -> Counter:
        counts = Counter()
        for tech, pattern in TECH_PATTERNS.items():
            n = len(pattern.findall(text))
            if n:
                counts[tech] = n
        return counts

    def skills_to_learn(self, profile: dict, issue: dict, text: str, limit: int = 4):
        known = set(profile["skills"])
        counts = self.technologies_in(text)
        lang = issue["repo"].get("language", "").lower()
        if lang in LANGUAGE_SKILLS:
            counts[lang] += 3                   # the repo's main language is always relevant
        return [t for t, _ in counts.most_common() if t not in known][:limit]

    # ---------- score parts (each returns 0.0 - 1.0) ----------
    def _skill_fraction(self, profile, issue, text):
        skills = profile["skills"]
        lang_skills = [s for s in skills if s in LANGUAGE_SKILLS]
        other_skills = [s for s in skills if s not in LANGUAGE_SKILLS]
        repo_lang = issue["repo"].get("language", "").lower()

        matched_other = [s for s in other_skills if keyword_hit(TECH_KEYWORDS.get(s, [s]), text)]
        matched_lang = [s for s in lang_skills if LANGUAGE_SKILLS[s] == repo_lang]
        in_text_lang = [s for s in lang_skills if s not in matched_lang and keyword_hit(TECH_KEYWORDS.get(s, [s]), text)]

        lang_part = 1.0 if matched_lang else (0.5 if in_text_lang else 0.0)
        other_part = min(1.0, len(matched_other) / min(len(other_skills), 2)) if other_skills else 0.0

        if lang_skills and other_skills:
            fraction = 0.6 * lang_part + 0.4 * other_part
        elif lang_skills:
            fraction = lang_part
        else:
            fraction = other_part
        return fraction, matched_lang, matched_other + in_text_lang

    def _interest_fraction(self, profile, text):
        interests = profile["interests"]
        if not interests:
            return 0.5, []                       # neutral: nothing to match, nothing to punish
        matched = []
        for interest in interests:
            words = INTEREST_KEYWORDS.get(interest, []) + [interest]
            if keyword_hit(words, text):
                matched.append(interest)
        return min(1.0, len(matched) / min(len(interests), 2)), matched

    def _repo_health(self, issue):
        stars = issue["repo"].get("stars", 0)
        star_part = min(1.0, math.log10(stars + 1) / 4)          # 10,000 stars -> 1.0
        age = days_since(issue["updated_at"])
        recency = 1.0 if age <= 30 else 0.6 if age <= 90 else 0.3 if age <= 365 else 0.0
        return 0.5 * star_part + 0.5 * recency, age

    def _issue_quality(self, issue):
        labels = [l.lower() for l in issue.get("labels", [])]
        friendly = any(f in l for l in labels for f in FRIENDLY_LABELS)
        score = (0.4 if friendly else 0.0) + (0.3 if len(issue.get("body", "")) >= 150 else 0.0) \
            + (0.3 if issue.get("comments", 0) <= 5 else 0.0)
        return score, friendly

    # ---------- main scoring ----------
    def score_issue(self, profile: dict, issue: dict, similarity: float = None, semantic: float = None) -> dict:
        """`similarity` is the TF-IDF cosine value (0-1) for this issue; None means "not computed" (rules only).
        `semantic` is the embedding similarity (0-1); None means "no embeddings" (the Sprint 1 blend is used unchanged)."""
        text = issue_text(issue)
        difficulty = self.estimate_difficulty(issue)
        skill_f, matched_lang, matched_other = self._skill_fraction(profile, issue, text)
        interest_f, matched_interests = self._interest_fraction(profile, text)
        if similarity is not None and semantic is not None:      # rules + TF-IDF + embeddings
            text_part = TFIDF_WEIGHT_SEM * similarity + SEMANTIC_WEIGHT * semantic
            skill_f = RULE_WEIGHT_SEM * skill_f + text_part
            if profile["interests"]:
                interest_f = RULE_WEIGHT_SEM * interest_f + text_part
        elif similarity is not None:             # blend keyword rules with scikit-learn TF-IDF similarity
            skill_f = RULE_WEIGHT * skill_f + TFIDF_WEIGHT * similarity
            if profile["interests"]:
                interest_f = RULE_WEIGHT * interest_f + TFIDF_WEIGHT * similarity
        elif semantic is not None:               # scikit-learn missing but embeddings available
            skill_f = RULE_WEIGHT * skill_f + TFIDF_WEIGHT * semantic
            if profile["interests"]:
                interest_f = RULE_WEIGHT * interest_f + TFIDF_WEIGHT * semantic
        distance = abs(LEVELS[profile["experience_level"]] - LEVEL_NAMES.index(difficulty))
        fit_f = DIFFICULTY_FIT[distance]
        health_f, age_days = self._repo_health(issue)
        quality_f, friendly = self._issue_quality(issue)

        breakdown = {
            "skill_match": round(skill_f * WEIGHTS["skill_match"], 1),
            "interest_match": round(interest_f * WEIGHTS["interest_match"], 1),
            "difficulty_fit": round(fit_f * WEIGHTS["difficulty_fit"], 1),
            "repo_health": round(health_f * WEIGHTS["repo_health"], 1),
            "issue_quality": round(quality_f * WEIGHTS["issue_quality"], 1),
        }
        total = round(min(100.0, sum(breakdown.values())), 1)

        reasons = []
        if matched_lang:
            reasons.append(f"Repository language {issue['repo']['language']} matches your skills")
        if matched_other:
            reasons.append("Mentions your skills: " + ", ".join(matched_other[:3]))
        if matched_interests:
            reasons.append("Matches your interest in " + ", ".join(matched_interests))
        level = profile["experience_level"]
        if distance == 0:
            reasons.append(f"{difficulty} difficulty fits your {level} level")
        elif LEVEL_NAMES.index(difficulty) > LEVELS[level]:
            reasons.append(f"{difficulty} difficulty - a stretch for a {level}, good for growth")
        else:
            reasons.append(f"{difficulty} difficulty - easier than your {level} level")
        if similarity is not None and similarity >= 0.6:
            reasons.append("Issue text is a close TF-IDF match to your skills and interests")
        if semantic is not None and semantic >= 0.6:
            reasons.append("Issue text is semantically close to your skills and interests")
        if friendly:
            reasons.append("Labelled as beginner-friendly / help wanted")
        if age_days <= 30:
            reasons.append("Recently active")

        repo = issue["repo"]
        return {
            "issue_title": issue["title"], "issue_url": issue["url"], "issue_number": issue["number"],
            "repo_full_name": repo["full_name"], "repo_url": repo["url"],
            "repo_description": repo.get("description", ""), "repo_language": repo.get("language", ""),
            "repo_stars": repo.get("stars", 0), "labels": issue.get("labels", []),
            "comments": issue.get("comments", 0), "issue_updated_at": issue["updated_at"],
            "days_since_update": age_days,
            "match_score": total, "score_breakdown": breakdown, "difficulty": difficulty,
            "skills_to_learn": self.skills_to_learn(profile, issue, text), "reasons": reasons,
            "text_similarity": None if similarity is None else round(similarity, 3),
            "semantic_similarity": None if semantic is None else round(semantic, 3),
            "related_code": [],
            "ai_summary": None,
        }

    def recommend(self, profile: dict, issues: list, limit: int = 20, max_per_repo: int = 4, semantic: list = None) -> list:
        """`semantic` (optional): one embedding similarity per issue, from SemanticSimilarity.scores()."""
        sims = TextSimilarity().scores(profile, issues)
        sem = semantic if semantic is not None and len(semantic) == len(issues) else [None] * len(issues)
        scored = [self.score_issue(profile, i, sim, s) for i, sim, s in zip(issues, sims, sem)]
        scored.sort(key=lambda r: (-r["match_score"], r["days_since_update"]))
        results, per_repo = [], Counter()
        for rec in scored:                       # keep variety: not more than 4 issues from one repository
            if per_repo[rec["repo_full_name"]] < max_per_repo:
                per_repo[rec["repo_full_name"]] += 1
                results.append(rec)
            if len(results) >= limit:
                break
        return results


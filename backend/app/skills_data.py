"""Static knowledge used by the recommendation engine (aliases, keywords, labels)."""
import re

LEVELS = {"beginner": 0, "intermediate": 1, "advanced": 2}
LEVEL_NAMES = ["Beginner", "Intermediate", "Advanced"]

# What users type  ->  canonical skill name
SKILL_ALIASES = {
    "js": "javascript", "ts": "typescript", "py": "python", "golang": "go",
    "cpp": "c++", "csharp": "c#", "c sharp": "c#",
    "nodejs": "node", "node.js": "node", "reactjs": "react", "react.js": "react",
    "vuejs": "vue", "vue.js": "vue", "nextjs": "next.js", "angularjs": "angular",
    "html5": "html", "css3": "css", "postgres": "postgresql", "mongo": "mongodb",
    "k8s": "kubernetes", "ml": "machine learning", "ai": "machine learning",
    "tf": "tensorflow", "expressjs": "express", "express.js": "express",
}

# Canonical skill -> GitHub "language" name (programming languages only)
LANGUAGE_SKILLS = {
    "python": "python", "javascript": "javascript", "typescript": "typescript",
    "java": "java", "go": "go", "rust": "rust", "c++": "c++", "c#": "c#",
    "c": "c", "php": "php", "ruby": "ruby", "kotlin": "kotlin", "swift": "swift",
    "dart": "dart", "scala": "scala", "html": "html", "css": "css",
}

# Technology -> words that show it is used in an issue/repository text.
# (Plain "go" and "c" are deliberately absent: they are ordinary English / too noisy.)
TECH_KEYWORDS = {
    "python": ["python"], "javascript": ["javascript"], "typescript": ["typescript"],
    "java": ["java"], "go": ["golang"], "rust": ["rust"], "c++": ["c++"], "c#": ["c#", ".net"],
    "php": ["php"], "ruby": ["ruby"], "kotlin": ["kotlin"], "swift": ["swift"], "dart": ["dart"],
    "html": ["html"], "css": ["css", "scss", "sass"],
    "react": ["react", "jsx"], "vue": ["vue"], "angular": ["angular"], "next.js": ["next.js", "nextjs"],
    "node": ["node.js", "nodejs", "node"], "express": ["express.js", "expressjs"],
    "tailwind": ["tailwind", "tailwindcss"], "graphql": ["graphql"], "rest api": ["rest api", "restful"],
    "django": ["django"], "flask": ["flask"], "fastapi": ["fastapi"], "spring": ["spring boot", "spring"],
    "sql": ["sql", "sqlite"], "postgresql": ["postgresql", "postgres"], "mysql": ["mysql"],
    "mongodb": ["mongodb", "mongoose"], "redis": ["redis"],
    "pandas": ["pandas"], "numpy": ["numpy"], "machine learning": ["machine learning", "scikit-learn", "sklearn"],
    "tensorflow": ["tensorflow", "keras"], "pytorch": ["pytorch"],
    "docker": ["docker", "dockerfile", "docker-compose"], "kubernetes": ["kubernetes", "helm"],
    "git": ["git", "rebase"], "github actions": ["github actions", "workflow"], "ci/cd": ["ci/cd", "pipeline"],
    "linux": ["linux", "bash", "shell script"], "aws": ["aws", "s3", "lambda"], "terraform": ["terraform"],
    "testing": ["pytest", "jest", "unit test", "unit tests", "test coverage", "mocha"],
    "documentation": ["documentation", "readme", "docs", "typo"], "markdown": ["markdown"],
    "android": ["android"], "flutter": ["flutter"], "react native": ["react native", "react-native"],
    "accessibility": ["accessibility", "a11y", "aria"], "security": ["security", "xss", "csrf", "vulnerability"],
    "api": ["api", "endpoint", "swagger", "openapi"], "cli": ["cli", "command line", "command-line"],
    "web scraping": ["scraping", "scraper", "beautifulsoup"], "data science": ["data science", "jupyter", "notebook"],
}

# Extra words that signal an interest area
INTEREST_KEYWORDS = {
    "web development": ["web", "frontend", "front-end", "backend", "website", "html", "css", "react", "django"],
    "machine learning": ["machine learning", "ml", "deep learning", "model", "neural", "scikit-learn", "pytorch", "tensorflow"],
    "data science": ["data", "pandas", "analysis", "jupyter", "visualization", "dataset"],
    "devops": ["devops", "docker", "kubernetes", "ci/cd", "deployment", "terraform", "pipeline"],
    "mobile": ["android", "ios", "flutter", "mobile", "react native", "kotlin", "swift"],
    "security": ["security", "vulnerability", "auth", "encryption", "xss"],
    "games": ["game", "unity", "godot", "pygame"],
    "documentation": ["docs", "documentation", "readme", "tutorial"],
    "cloud": ["cloud", "aws", "azure", "gcp", "serverless"],
    "cli tools": ["cli", "command line", "terminal"],
}

BEGINNER_LABELS = ["good first issue", "good-first-issue", "beginner", "easy", "starter",
                   "first-timers", "first timers", "newcomer", "low hanging", "low-hanging"]
DOC_LABELS = ["documentation", "docs", "typo"]
HARD_LABELS = ["hard", "complex", "advanced", "difficult", "expert", "performance", "security", "breaking"]
FEATURE_LABELS = ["enhancement", "feature", "refactor"]
FRIENDLY_LABELS = ["good first issue", "good-first-issue", "help wanted", "help-wanted", "beginner", "starter"]


def normalize_skill(text: str) -> str:
    """Lower-case, trim and map aliases (e.g. 'JS' -> 'javascript')."""
    t = re.sub(r"\s+", " ", text.strip().lower())
    return SKILL_ALIASES.get(t, t)


def pick_query_languages(skills):
    """Programming languages (in the user's order) to use in the GitHub search.
    html/css are used only if the user listed no other language."""
    langs = [LANGUAGE_SKILLS[s] for s in skills if s in LANGUAGE_SKILLS]
    main = [l for l in langs if l not in ("html", "css")]
    return main or langs

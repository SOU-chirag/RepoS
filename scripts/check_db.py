"""Verify the REAL MongoDB connection used by RepoLens.

Usage (from the project root):   python scripts/check_db.py
It pings the server, writes one temporary document, reads it back, deletes it and creates the indexes.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from pymongo.errors import PyMongoError   # noqa: E402

from app import database                  # noqa: E402
from app.config import settings           # noqa: E402

print(f"Connecting to {settings.MONGO_URI} (database '{settings.MONGO_DB_NAME}') ...")
try:
    info = database.get_client().server_info()          # real round trip to the server
    print("OK  server version:", info["version"])
    db = database.get_db()
    result = db.healthcheck.insert_one({"note": "repolens check"})
    found = db.healthcheck.find_one({"_id": result.inserted_id})
    assert found and found["note"] == "repolens check"
    db.healthcheck.delete_one({"_id": result.inserted_id})
    print("OK  write / read / delete works")
    database.create_indexes()
    print("OK  indexes created:", ", ".join(sorted(db.list_collection_names())))
except PyMongoError as exc:
    sys.exit(f"FAILED: {exc}\nIs MongoDB running? Is MONGO_URI in .env correct?")

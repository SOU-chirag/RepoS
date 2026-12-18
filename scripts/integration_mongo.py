"""Opt-in real MongoDB test; uses and drops only a randomly named test database."""
import os
import sys
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import database
from backend.app.config import settings
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

uri = os.environ['TEST_MONGO_URI']
client = MongoClient(uri, serverSelectionTimeoutMS=10000)
name = 'repolens_test_' + uuid.uuid4().hex
settings.MONGO_DB_NAME = name
database._client = client
try:
    assert database.ping()
    database.create_indexes()
    db = database.get_db()
    db.users.insert_one({'email': 'test@example.invalid'})
    try:
        db.users.insert_one({'email': 'test@example.invalid'})
    except DuplicateKeyError:
        pass
    else:
        raise AssertionError('Unique email index not enforced')
    assert db.users.count_documents({}) == 1
    print('Real MongoDB ping, indexes and uniqueness passed')
finally:
    client.drop_database(name)
    client.close()

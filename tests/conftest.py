"""Keep pytest on a local database. Never let tests write the cloud Mongo."""

import os

os.environ["MONGODB_URI2"] = ""
os.environ["MONGODB_URI"] = "mongodb://localhost:27017"
os.environ["MONGODB_DB_NAME"] = "api_backend_test"

import pytest

@pytest.fixture(scope="session", autouse=True)
def _local_test_database():
    from app.config import settings

    uri = settings.active_mongodb_uri
    if "mongodb.net" in uri:
        pytest.exit("Refusing to run tests against a cloud MongoDB URI")
    from pymongo import MongoClient

    client = MongoClient(uri, serverSelectionTimeoutMS=2000)
    client.drop_database(settings.mongodb_db_name)
    yield
    client.drop_database(settings.mongodb_db_name)
    client.close()

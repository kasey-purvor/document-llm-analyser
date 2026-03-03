"""Shared test fixtures."""

import uuid
from pathlib import Path

import pymongo
import pytest
import yaml


@pytest.fixture
def write_config(tmp_path):
    """Write a config dict as YAML to a temp file and return the path.

    Can be called multiple times within a single test - each call
    creates a uniquely-named file.
    """
    counter = [0]

    def _write(config_dict: dict) -> Path:
        counter[0] += 1
        path = tmp_path / f"config_{counter[0]}.yaml"
        with open(path, "w") as f:
            yaml.dump(config_dict, f)
        return path

    return _write


@pytest.fixture(scope="session")
def mongo_client():
    """Session-scoped MongoDB client — connects once per test session."""
    client = pymongo.MongoClient(
        "mongodb://localhost:27017", serverSelectionTimeoutMS=5000
    )
    client.admin.command("ping")
    yield client
    client.close()


@pytest.fixture
def test_db(mongo_client):
    """Function-scoped test database — unique per test, dropped after."""
    db_name = f"test_custom_analyser_{uuid.uuid4().hex[:8]}"
    db = mongo_client[db_name]
    yield db
    mongo_client.drop_database(db_name)

"""Shared test fixtures."""

from pathlib import Path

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

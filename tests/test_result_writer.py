"""Tests for the ResultWriter component."""

from pathlib import Path

from custom_analyser.result_writer import ResultWriter


class TestSetupRunDirectory:
    """Directory creation and config snapshot."""

    def test_creates_directory_tree_and_config(self, tmp_path):
        writer = ResultWriter("classification_v1", run_number=1, base_dir=tmp_path)
        config_yaml = "analysis_key: classification_v1\nprompt: Classify this.\n"

        run_dir = writer.setup_run_directory(config_yaml)

        expected = tmp_path / "output" / "classification_v1" / "run_1"
        assert run_dir == expected
        assert (expected / "results").is_dir()
        config_path = expected / "config.yaml"
        assert config_path.read_text() == config_yaml

    def test_run_directory_path_format(self, tmp_path):
        writer = ResultWriter("cross_refs", run_number=3, base_dir=tmp_path)
        run_dir = writer.setup_run_directory("key: cross_refs\n")
        assert run_dir == tmp_path / "output" / "cross_refs" / "run_3"
        assert run_dir.is_dir()

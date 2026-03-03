"""Disk output — atomic per-document writes, config snapshots, aggregation."""

import json
import os
from pathlib import Path


class ResultWriter:
    """Handles all disk output for a run.

    Constructor computes the run path: base_dir/output/{key}/run_{N}.
    Uses atomic writes (tmp + fsync + rename) for per-document results.
    See architecture.md Section 6 (Key Constraints).
    """

    def __init__(
        self,
        analysis_key: str,
        run_number: int,
        base_dir: Path = Path.cwd(),
    ):
        self._run_dir = base_dir / "output" / analysis_key / f"run_{run_number}"

    def setup_run_directory(self, config_yaml: str) -> Path:
        """Create the run directory tree and write the frozen config snapshot.

        Creates: output/{key}/run_{N}/results/
        Writes: output/{key}/run_{N}/config.yaml (verbatim copy of raw YAML)

        Returns the run directory path (orchestrator uses this for log handler setup).
        """
        results_dir = self._run_dir / "results"
        results_dir.mkdir(parents=True, exist_ok=True)
        config_path = self._run_dir / "config.yaml"
        config_path.write_text(config_yaml)
        return self._run_dir

    def write_result(self, doc_id: str, result: dict) -> None:
        """Atomically write a per-document result to disk.

        Write to .tmp -> fsync -> os.rename(). Ensures no partial files on crash.
        See architecture.md Section 6 (Atomic disk writes).
        """
        final_path = self._run_dir / "results" / f"{doc_id}.json"
        tmp_path = final_path.with_suffix(".json.tmp")
        data = json.dumps(result, indent=2)
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        try:
            os.write(fd, data.encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(str(tmp_path), str(final_path))

    def write_aggregation(self, aggregation: dict) -> None:
        """Write the aggregation summary to disk.

        Plain write (not atomic) — this is a one-shot post-processing step,
        not crash-recovery critical.
        """
        agg_path = self._run_dir / "aggregation.json"
        agg_path.write_text(json.dumps(aggregation, indent=2))

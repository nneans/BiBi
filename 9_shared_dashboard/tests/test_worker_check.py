"""Exercise setup checks without any claims, network requests, or model files."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


WORKER = Path(__file__).resolve().parents[1] / "analysis-worker"
sys.path.insert(0, str(WORKER))
from check_worker import check


class WorkerCheckTest(unittest.TestCase):
    def test_uses_preflight_and_leaves_no_analysis_output(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            repo, cache = root / "source", root / "cache"
            repo.mkdir()
            config = {"repo_path": repo, "cache_dir": cache, "device": "cpu"}
            with patch("check_worker.Pipeline") as pipeline, patch(
                "check_worker.configured_device", return_value="cpu",
            ):
                pipeline.return_value.model_id = "fixture"
                self.assertEqual(check(config), {"status": "ready", "checkpoint_id": "fixture", "device": "cpu"})
                pipeline.return_value._preflight.assert_called_once_with()
            self.assertFalse((cache / "runs").exists())
            self.assertFalse((cache / "daily-success.json").exists())

    def test_refuses_cache_in_upstream_checkout(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            repo = Path(directory)
            with self.assertRaisesRegex(ValueError, "outside"):
                check({"repo_path": repo, "cache_dir": repo / "cache", "device": "cpu"})
            self.assertFalse((repo / "cache").exists())

    def test_cuda_configuration_reports_local_unavailability(self):
        from check_worker import configured_device

        with patch.dict(sys.modules, {"torch": SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False))}):
            with self.assertRaisesRegex(RuntimeError, "CUDA"):
                configured_device("cuda")
            self.assertEqual(configured_device("auto"), "cpu")


if __name__ == "__main__":
    unittest.main()

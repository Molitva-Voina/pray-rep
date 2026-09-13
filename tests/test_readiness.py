import tempfile
import unittest
from pathlib import Path

from worker.readiness import mark_not_ready, mark_ready


class ReadinessTests(unittest.TestCase):
    def test_marker_lifecycle_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "transcriber-ready"

            mark_not_ready(marker)
            self.assertFalse(marker.exists())

            mark_ready(marker)
            self.assertEqual(marker.read_text(encoding="utf-8"), "ready\n")

            mark_not_ready(marker)
            mark_not_ready(marker)
            self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()

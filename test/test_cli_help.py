import subprocess
import sys
from unittest import TestCase


class SoundscrapeHelpTests(TestCase):
    def test_help_flag(self):
        result = subprocess.run(
            [sys.executable, "soundscrape.py", "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage: soundscrape <file.mp3|file.flac>", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_short_help_flag(self):
        result = subprocess.run(
            [sys.executable, "soundscrape.py", "-h"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage: soundscrape <file.mp3|file.flac>", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

import os
import subprocess
import sys
from unittest import TestCase


MISSING_SECRETS = "/tmp/soundscrape-no-such-secrets.yaml"


def _run_without_secrets(code):
    env = os.environ.copy()
    env["SOUNDSCRAPE_SECRETS_PATH"] = MISSING_SECRETS
    env["PYTHONPATH"] = os.getcwd()
    return subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class LazySecretsTests(TestCase):
    def test_import_spoti_without_secrets(self):
        result = _run_without_secrets("import spoti")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_import_google_images_search_without_secrets(self):
        result = _run_without_secrets("import google_images_search")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_import_ai_client_without_secrets(self):
        result = _run_without_secrets("import ai_client")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_import_ai_api_tests_without_secrets(self):
        result = _run_without_secrets(
            "import runpy; runpy.run_path('test/test_ai_api.py')"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_import_soundscrape_without_secrets(self):
        result = _run_without_secrets("import soundscrape")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_spotify_token_missing_secrets(self):
        result = _run_without_secrets("from spoti import get_token; get_token()")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileNotFoundError", result.stderr)
        self.assertIn(MISSING_SECRETS, result.stderr)

    def test_serpapi_missing_secrets(self):
        code = (
            "from google_images_search import serpapi_reverse_image\n"
            "serpapi_reverse_image('https://example.com/cover.jpg', 1)\n"
        )
        result = _run_without_secrets(code)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileNotFoundError", result.stderr)
        self.assertIn(MISSING_SECRETS, result.stderr)

    def test_ai_client_missing_secrets(self):
        code = (
            "import runpy\n"
            "mod = runpy.run_path('test/test_ai_api.py')\n"
            "mod['_get_ai_client']()\n"
        )
        result = _run_without_secrets(code)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileNotFoundError", result.stderr)
        self.assertIn(MISSING_SECRETS, result.stderr)

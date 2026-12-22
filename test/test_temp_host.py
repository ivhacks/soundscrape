from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
import tempfile
import threading
from unittest import TestCase
from unittest.mock import patch

from PIL import Image
import pytest

from img_diff import image_difference
from temp_host import (
    TempHostError,
    load_soundslurp_config,
    scale_down_image,
    upload_soundslurp,
    upload_temp_image,
)


IMAGE_PATH = "test/test_art/knock2_nolimit.jpg"
TOKEN = "test-token-abc123"
PUBLIC_URL = "https://img.soundslurp.com/t/abc.jpg"
NO_SOUNDSLURP_ENV = {
    "SOUNDSLURP_TEMP_IMAGE_URL": "",
    "SOUNDSLURP_TEMP_IMAGE_TOKEN": "",
    "SOUNDSCRAPE_SECRETS_PATH": "/tmp/soundscrape-no-such-secrets.yaml",
}


def start_server(test, status, body):
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            received["path"] = self.path
            received["authorization"] = self.headers["Authorization"]
            received["content_type"] = self.headers["Content-Type"]
            received["body"] = self.rfile.read(length)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,))
    thread.start()
    test.addCleanup(thread.join)
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    return base_url, received


def write_secrets(test, secrets):
    handle = tempfile.NamedTemporaryFile("w", delete=False, suffix=".yaml")
    json.dump(secrets, handle)
    handle.close()
    test.addCleanup(os.unlink, handle.name)
    return handle.name


def good_body():
    return json.dumps({"url": PUBLIC_URL, "expires_at": 1766275200}).encode()


def scaled_test_image():
    with open(IMAGE_PATH, "rb") as f:
        return scale_down_image(f.read())


@pytest.mark.xdist_group(name="temp_host")
class TempHostTests(TestCase):
    def test_upload_201_returns_url(self):
        base_url, received = start_server(self, 201, good_body())
        image_bytes = scaled_test_image()

        url = upload_soundslurp(image_bytes, base_url=base_url, token=TOKEN)

        self.assertEqual(url, PUBLIC_URL)
        self.assertEqual(received["path"], "/api/temp-images")
        self.assertEqual(received["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(received["content_type"], "image/jpeg")
        self.assertEqual(received["body"], image_bytes)
        self.assertEqual(Image.open(BytesIO(received["body"])).format, "JPEG")

    def test_upload_200_returns_url(self):
        base_url, received = start_server(self, 200, good_body())
        image_bytes = scaled_test_image()

        url = upload_soundslurp(image_bytes, base_url=base_url, token=TOKEN)

        self.assertEqual(url, PUBLIC_URL)
        self.assertEqual(received["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(received["content_type"], "image/jpeg")
        self.assertEqual(received["body"], image_bytes)

    def test_upload_strips_trailing_slash_from_base_url(self):
        base_url, received = start_server(self, 201, good_body())

        upload_soundslurp(scaled_test_image(), base_url=base_url + "/", token=TOKEN)

        self.assertEqual(received["path"], "/api/temp-images")

    def test_env_vars_override_secrets(self):
        secrets_path = write_secrets(
            self,
            {
                "soundslurp_temp_image_url": "https://secrets.example.com",
                "soundslurp_temp_image_token": "secrets-token",
            },
        )
        env = {
            "SOUNDSLURP_TEMP_IMAGE_URL": "https://env.example.com",
            "SOUNDSLURP_TEMP_IMAGE_TOKEN": "env-token",
            "SOUNDSCRAPE_SECRETS_PATH": secrets_path,
        }
        with patch.dict(os.environ, env):
            base_url, token = load_soundslurp_config()

        self.assertEqual(base_url, "https://env.example.com")
        self.assertEqual(token, "env-token")

    def test_env_vars_used_for_upload(self):
        base_url, received = start_server(self, 201, good_body())
        secrets_path = write_secrets(
            self,
            {
                "soundslurp_temp_image_url": "http://127.0.0.1:1",
                "soundslurp_temp_image_token": "secrets-token",
            },
        )
        env = {
            "SOUNDSLURP_TEMP_IMAGE_URL": base_url,
            "SOUNDSLURP_TEMP_IMAGE_TOKEN": "env-token",
            "SOUNDSCRAPE_SECRETS_PATH": secrets_path,
        }
        with patch.dict(os.environ, env):
            url = upload_soundslurp(scaled_test_image())

        self.assertEqual(url, PUBLIC_URL)
        self.assertEqual(received["authorization"], "Bearer env-token")

    def test_secrets_fallback_when_env_unset(self):
        base_url, received = start_server(self, 201, good_body())
        secrets_path = write_secrets(
            self,
            {
                "soundslurp_temp_image_url": base_url,
                "soundslurp_temp_image_token": "secrets-token",
            },
        )
        env = dict(NO_SOUNDSLURP_ENV)
        env["SOUNDSCRAPE_SECRETS_PATH"] = secrets_path
        with patch.dict(os.environ, env):
            config_url, config_token = load_soundslurp_config()
            url = upload_soundslurp(scaled_test_image())

        self.assertEqual(config_url, base_url)
        self.assertEqual(config_token, "secrets-token")
        self.assertEqual(url, PUBLIC_URL)
        self.assertEqual(received["authorization"], "Bearer secrets-token")

    def test_default_url_when_not_configured(self):
        secrets_path = write_secrets(
            self, {"soundslurp_temp_image_token": "secrets-token"}
        )
        env = dict(NO_SOUNDSLURP_ENV)
        env["SOUNDSCRAPE_SECRETS_PATH"] = secrets_path
        with patch.dict(os.environ, env):
            base_url, token = load_soundslurp_config()

        self.assertEqual(base_url, "https://api.soundslurp.com")
        self.assertEqual(token, "secrets-token")

    def test_default_url_with_token_from_env_and_no_secrets_file(self):
        env = dict(NO_SOUNDSLURP_ENV)
        env["SOUNDSLURP_TEMP_IMAGE_TOKEN"] = "env-token"
        with patch.dict(os.environ, env):
            base_url, token = load_soundslurp_config()

        self.assertEqual(base_url, "https://api.soundslurp.com")
        self.assertEqual(token, "env-token")

    def test_missing_token_raises(self):
        with patch.dict(os.environ, NO_SOUNDSLURP_ENV):
            with self.assertRaises(TempHostError) as ctx:
                load_soundslurp_config()

        self.assertIn("SOUNDSLURP_TEMP_IMAGE_TOKEN", str(ctx.exception))
        self.assertIn("soundslurp_temp_image_token", str(ctx.exception))

    def test_missing_token_raises_from_upload_temp_image(self):
        with patch.dict(os.environ, NO_SOUNDSLURP_ENV):
            with self.assertRaises(TempHostError) as ctx:
                upload_temp_image(IMAGE_PATH)

        self.assertIn("SOUNDSLURP_TEMP_IMAGE_TOKEN", str(ctx.exception))

    def test_empty_token_in_secrets_raises(self):
        secrets_path = write_secrets(self, {"soundslurp_temp_image_token": ""})
        env = dict(NO_SOUNDSLURP_ENV)
        env["SOUNDSCRAPE_SECRETS_PATH"] = secrets_path
        with patch.dict(os.environ, env):
            with self.assertRaises(TempHostError) as ctx:
                load_soundslurp_config()

        self.assertIn("soundslurp_temp_image_token", str(ctx.exception))

    def test_http_401_raises(self):
        base_url, _ = start_server(self, 401, b'{"error": "unauthorized"}')

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("HTTP 401", str(ctx.exception))

    def test_http_500_raises(self):
        base_url, _ = start_server(self, 500, b'{"error": "boom"}')

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("HTTP 500", str(ctx.exception))

    def test_http_503_raises(self):
        base_url, _ = start_server(self, 503, b'{"error": "unavailable"}')

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("HTTP 503", str(ctx.exception))

    def test_invalid_json_raises(self):
        base_url, _ = start_server(self, 201, b"not json at all")

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("invalid JSON", str(ctx.exception))

    def test_json_list_raises(self):
        base_url, _ = start_server(self, 201, b'["https://img.example.com/a.jpg"]')

        with self.assertRaises(TempHostError):
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

    def test_missing_url_raises(self):
        base_url, _ = start_server(self, 201, b'{"expires_at": 1766275200}')

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("bad url", str(ctx.exception))

    def test_empty_url_raises(self):
        base_url, _ = start_server(self, 201, b'{"url": "", "expires_at": 1}')

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("bad url", str(ctx.exception))

    def test_non_http_url_raises(self):
        base_url, _ = start_server(
            self, 201, b'{"url": "ftp://img.example.com/a.jpg", "expires_at": 1}'
        )

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("bad url", str(ctx.exception))

    def test_non_string_url_raises(self):
        base_url, _ = start_server(self, 201, b'{"url": 42, "expires_at": 1}')

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=base_url, token=TOKEN)

        self.assertIn("bad url", str(ctx.exception))

    def test_connection_error_raises(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        dead_url = f"http://127.0.0.1:{server.server_address[1]}"
        server.server_close()

        with self.assertRaises(TempHostError) as ctx:
            upload_soundslurp(scaled_test_image(), base_url=dead_url, token=TOKEN)

        self.assertIn(dead_url, str(ctx.exception))

    def test_upload_temp_image_end_to_end(self):
        base_url, received = start_server(self, 201, good_body())
        env = dict(NO_SOUNDSLURP_ENV)
        env["SOUNDSLURP_TEMP_IMAGE_URL"] = base_url
        env["SOUNDSLURP_TEMP_IMAGE_TOKEN"] = TOKEN
        with patch.dict(os.environ, env):
            url = upload_temp_image(IMAGE_PATH)

        self.assertEqual(url, PUBLIC_URL)
        self.assertEqual(received["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(received["content_type"], "image/jpeg")
        uploaded = Image.open(BytesIO(received["body"]))
        self.assertEqual(uploaded.format, "JPEG")
        self.assertEqual(uploaded.size, (300, 300))
        with open(IMAGE_PATH, "rb") as f:
            original_image = f.read()
        self.assertLessEqual(image_difference(original_image, received["body"]), 2)

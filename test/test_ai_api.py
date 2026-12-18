import base64
import os
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from openai import OpenAI
from pydantic import BaseModel
import pytest

from ai_client import (
    chat_parse,
    chat_text,
    get_ai_client,
    text_model,
    vision_model,
    vision_text,
    web_model,
    web_search,
)


def _get_ai_client() -> OpenAI:
    return get_ai_client()


class Answer(BaseModel):
    word: str


def _client_with_text(text):
    client = Mock()
    message = SimpleNamespace(content=text, parsed=None)
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=message)]
    )
    return client


@pytest.mark.xdist_group(name="ai_api")
class AiApiTests(TestCase):
    def test_basic(self):
        text = chat_text("do you love knock2? answer with only one word")
        self.assertTrue(len(text) > 0)

    def test_image_comprehension(self):
        with open("test/cat.jpg", "rb") as f:
            image_b64 = base64.b64encode(f.read()).decode("utf-8")

        text = vision_text(
            image_b64, "jpeg", "Describe this image in one short sentance."
        )
        print(text)
        self.assertTrue("cat" in text.lower())


class AiClientOfflineTests(TestCase):
    def test_client_reads_openrouter_key(self):
        handle = tempfile.NamedTemporaryFile("w", delete=False, suffix=".yaml")
        handle.write("openrouter_api_key: test-key-123\n")
        handle.close()
        try:
            with patch.dict(os.environ, {"SOUNDSCRAPE_SECRETS_PATH": handle.name}):
                client = get_ai_client()
        finally:
            os.remove(handle.name)

        self.assertEqual(client.api_key, "test-key-123")
        self.assertIn("openrouter.ai/api/v1", str(client.base_url))

    def test_text_model_env_override(self):
        with patch.dict(os.environ, {"SOUNDSCRAPE_AI_TEXT_MODEL": "@preset/iv"}):
            self.assertEqual(text_model(), "@preset/iv")

    def test_web_model_env_override(self):
        with patch.dict(os.environ, {"SOUNDSCRAPE_AI_WEB_MODEL": "@preset/search"}):
            self.assertEqual(web_model(), "@preset/search")

    def test_vision_model_env_override(self):
        with patch.dict(os.environ, {"SOUNDSCRAPE_AI_VISION_MODEL": "@preset/eyes"}):
            self.assertEqual(vision_model(), "@preset/eyes")

    def test_chat_text_uses_text_model(self):
        client = _client_with_text("yes")
        with patch("ai_client.get_ai_client", return_value=client):
            text = chat_text("hi")
        self.assertEqual(text, "yes")
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], text_model())
        self.assertEqual(kwargs["messages"][0]["content"], "hi")

    def test_chat_text_rejects_empty_content(self):
        client = _client_with_text("   ")
        with patch("ai_client.get_ai_client", return_value=client):
            with self.assertRaises(ValueError):
                chat_text("hi")

    def test_chat_parse_uses_schema(self):
        client = Mock()
        parsed = Answer(word="yes")
        message = SimpleNamespace(parsed=parsed)
        client.chat.completions.parse.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message)]
        )
        with patch("ai_client.get_ai_client", return_value=client):
            result = chat_parse("say yes", Answer)
        self.assertEqual(result.word, "yes")
        kwargs = client.chat.completions.parse.call_args.kwargs
        self.assertEqual(kwargs["model"], text_model())
        self.assertIs(kwargs["response_format"], Answer)
        self.assertEqual(
            kwargs["extra_body"], {"provider": {"require_parameters": True}}
        )

    def test_chat_parse_rejects_wrong_type(self):
        client = Mock()
        message = SimpleNamespace(parsed=None)
        client.chat.completions.parse.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message)]
        )
        with patch("ai_client.get_ai_client", return_value=client):
            with self.assertRaises(ValueError):
                chat_parse("say yes", Answer)

    def test_web_search_sends_web_plugin(self):
        client = _client_with_text("Artists: Zedd")
        with patch("ai_client.get_ai_client", return_value=client):
            text = web_search("who made clarity")
        self.assertEqual(text, "Artists: Zedd")
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], web_model())
        self.assertEqual(kwargs["extra_body"], {"plugins": [{"id": "web"}]})
        self.assertEqual(kwargs["messages"][0]["content"], "who made clarity")

    def test_web_search_rejects_empty_content(self):
        client = _client_with_text("")
        with patch("ai_client.get_ai_client", return_value=client):
            with self.assertRaises(ValueError):
                web_search("who")

    def test_vision_text_sends_data_uri(self):
        client = _client_with_text("a cat")
        with patch("ai_client.get_ai_client", return_value=client):
            text = vision_text("QUJD", "jpeg", "what is this")
        self.assertEqual(text, "a cat")
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], vision_model())
        parts = kwargs["messages"][0]["content"]
        self.assertEqual(parts[0]["text"], "what is this")
        self.assertEqual(parts[1]["image_url"]["url"], "data:image/jpeg;base64,QUJD")

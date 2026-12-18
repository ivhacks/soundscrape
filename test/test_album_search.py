import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from openai import OpenAI
from pydantic import BaseModel
import yaml

from album_search import (
    AlbumTemplate,
    _final_answer_text,
    identify_album,
    most_famous_artist,
    structure_prompt,
)


def _get_grok_client() -> OpenAI:
    with open(os.environ.get("SOUNDSCRAPE_SECRETS_PATH", "secrets.yaml"), "r") as f:
        config = yaml.safe_load(f)
        xai_api_key = config["xai_api_key"]
    return OpenAI(api_key=xai_api_key, base_url="https://api.x.ai/v1")


def _call_grok_search(client: OpenAI, prompt: str) -> str:
    response = client.responses.create(
        model="grok-4.5",
        input=prompt,
        tools=[{"type": "web_search"}],
    )
    assert response.output_text
    return response.output_text


def _call_grok_structure(client: OpenAI, prompt: str, schema: type[BaseModel]):
    completion = client.beta.chat.completions.parse(
        model="grok-4.5",
        messages=[{"role": "user", "content": prompt}],
        response_format=schema,
    )
    return completion.choices[0].message.parsed


# no shared mutable state; parallel AI calls ok
class AlbumSearchTests(TestCase):
    def test_knock2_fast_n_slow(self):
        album = identify_album("knock2", "fast n slow")
        self.assertEqual(album.title, "nolimit")
        self.assertEqual(album.single, False)
        self.assertEqual(album.year, 2025)

    def test_audien_bittersweet(self):
        # was a 2025 single, then landed on First Love (released Oct 3 2025)
        album = identify_album("audien, shallou, rosie darling", "bittersweet")
        self.assertEqual(album.title, "First Love")
        self.assertEqual(album.single, False)
        self.assertEqual(album.year, 2025)

    def test_kevin_gates_2_phones(self):
        album = identify_album("Kevin Gates", "2 Phones")
        self.assertEqual(album.title, "Islah")
        self.assertEqual(album.single, False)
        self.assertEqual(album.year, 2016)

    def test_most_famous_artist_skrillex(self):
        # Test the exact scenario from test_push - Skrillex should be identified as most famous
        artist = most_famous_artist("Hamdi, Taichu, OFFAIAH, Skrillex")
        self.assertEqual(artist, "Skrillex")


class PromptTests(TestCase):
    def setUp(self):
        self.client = _get_grok_client()

    # def test_ignores_unreleased_albums_first_response(self):
    #     """
    #     The song bittersweet is on the album first love, which is not yet released.
    #     The prompt should not mention first love.
    #     """
    #     prompt = search_prompt("audien, shallou, rosie darling", "bittersweet")
    #     for _ in range(5):
    #         response = _call_grok_search(self.client, prompt)
    #         self.assertIsNotNone(response)
    #         assert response is not None
    #         self.assertNotIn("first love", response.lower())
    #         self.assertNotIn("harmony", response.lower())

    def test_ignores_unreleased_albums_second_response(self):
        prompt = structure_prompt(
            "audien, shallou, rosie darling",
            "bittersweet",
            "Bittersweet was released as a single in 2025 and will be on Audien's upcoming album, Harmony.",
        )
        for _ in range(2):
            parsed = _call_grok_structure(self.client, prompt, AlbumTemplate)
            self.assertIsInstance(parsed, AlbumTemplate)
            assert isinstance(parsed, AlbumTemplate)
            self.assertEqual(parsed.title, "Bittersweet")
            self.assertEqual(parsed.single, True)
            self.assertEqual(parsed.year, 2025)


def _message(text: str):
    return SimpleNamespace(
        type="message", content=[SimpleNamespace(type="output_text", text=text)]
    )


class FinalAnswerTests(TestCase):
    """offline checks: only grok's last message is the album answer"""

    def test_uses_last_message_not_search_notes(self):
        response = SimpleNamespace(
            output=[
                SimpleNamespace(type="reasoning", content=None),
                _message("I'll look up the release details for that track."),
                SimpleNamespace(type="web_search_call", content=None),
                _message(
                    "The single came out in early 2025; checking whether it later appeared on a released album."
                ),
                SimpleNamespace(type="web_search_call", content=None),
                _message("Bittersweet is on Audien's 2025 album First Love."),
            ],
            output_text=(
                "I'll look up the release details for that track."
                "The single came out in early 2025; checking whether it later appeared on a released album."
                "Bittersweet is on Audien's 2025 album First Love."
            ),
        )
        self.assertEqual(
            _final_answer_text(response),
            "Bittersweet is on Audien's 2025 album First Love.",
        )

    def test_falls_back_to_output_text(self):
        response = SimpleNamespace(
            output=[], output_text=" fast n slow is on knock2's 2025 album nolimit. "
        )
        self.assertEqual(
            _final_answer_text(response),
            "fast n slow is on knock2's 2025 album nolimit.",
        )

    def test_identify_album_structures_final_answer_only(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(
            output=[
                _message("Bittersweet was released as a single in 2025."),
                _message("Bittersweet is on Audien's 2025 album First Love."),
            ],
            output_text=(
                "Bittersweet was released as a single in 2025."
                "Bittersweet is on Audien's 2025 album First Love."
            ),
        )
        completion = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        parsed=AlbumTemplate(
                            title="First Love", single=False, year=2025
                        )
                    )
                )
            ]
        )
        client.beta.chat.completions.parse.return_value = completion

        with patch("album_search._get_grok_client", return_value=client):
            album = identify_album("audien, shallou, rosie darling", "bittersweet")

        self.assertEqual(album.title, "First Love")
        self.assertEqual(album.single, False)
        self.assertEqual(album.year, 2025)
        prompt = client.beta.chat.completions.parse.call_args.kwargs["messages"][0][
            "content"
        ]
        answer = prompt.split("-" * 86)[-1]
        self.assertEqual(
            answer.strip(), "Bittersweet is on Audien's 2025 album First Love."
        )

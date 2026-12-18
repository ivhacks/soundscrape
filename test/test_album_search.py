from unittest import TestCase
from unittest.mock import patch

from pydantic import BaseModel

from ai_client import chat_parse, web_search
from album_search import (
    AlbumTemplate,
    identify_album,
    most_famous_artist,
    structure_prompt,
)


def _call_ai_search(prompt: str) -> str:
    text = web_search(prompt)
    assert text
    return text


def _call_ai_structure(prompt: str, schema: type[BaseModel]):
    return chat_parse(prompt, schema)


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
    # def test_ignores_unreleased_albums_first_response(self):
    #     """
    #     The song bittersweet is on the album first love, which is not yet released.
    #     The prompt should not mention first love.
    #     """
    #     prompt = search_prompt("audien, shallou, rosie darling", "bittersweet")
    #     for _ in range(5):
    #         response = _call_ai_search(prompt)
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
            parsed = _call_ai_structure(prompt, AlbumTemplate)
            self.assertIsInstance(parsed, AlbumTemplate)
            assert isinstance(parsed, AlbumTemplate)
            self.assertEqual(parsed.title, "Bittersweet")
            self.assertEqual(parsed.single, True)
            self.assertEqual(parsed.year, 2025)


class IdentifyAlbumOfflineTests(TestCase):
    def test_identify_album_structures_search_answer(self):
        parsed = AlbumTemplate(title="First Love", single=False, year=2025)
        with (
            patch(
                "album_search.web_search",
                return_value="Bittersweet is on Audien's 2025 album First Love.",
            ) as search,
            patch("album_search.chat_parse", return_value=parsed) as structure,
        ):
            album = identify_album("audien, shallou, rosie darling", "bittersweet")

        self.assertEqual(album.title, "First Love")
        self.assertEqual(album.single, False)
        self.assertEqual(album.year, 2025)
        prompt = structure.call_args.args[0]
        answer = prompt.split("-" * 86)[-1]
        self.assertEqual(
            answer.strip(), "Bittersweet is on Audien's 2025 album First Love."
        )
        search.assert_called_once()

    def test_structure_retry_does_not_search_again(self):
        parsed = AlbumTemplate(title="nolimit", single=False, year=2025)
        with (
            patch(
                "album_search.web_search", return_value="fast n slow is on nolimit."
            ) as search,
            patch(
                "album_search.chat_parse",
                side_effect=[ValueError("bad parse"), parsed],
            ) as structure,
        ):
            album = identify_album("knock2", "fast n slow")

        self.assertEqual(album.title, "nolimit")
        self.assertEqual(search.call_count, 1)
        self.assertEqual(structure.call_count, 2)

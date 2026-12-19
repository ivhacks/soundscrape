import json
from unittest import TestCase

import pytest
import requests

from img_diff import image_difference
from spoti import (
    format_compact,
    get_art_url,
    get_token,
    is_remix_release_name,
    pick_album_from_tracks,
    tool_search_spotify,
)


def _track(album_name, album_type):
    return {
        "name": "Clarity (feat. Foxes)",
        "album": {
            "name": album_name,
            "album_type": album_type,
            "images": [{"url": f"https://example.com/{album_name}.jpg"}],
        },
    }


class SpotifyAlbumPickTests(TestCase):
    def test_remix_release_name_detects_remixes_ep(self):
        self.assertTrue(is_remix_release_name("Clarity (Remixes)"))
        self.assertTrue(is_remix_release_name("CLARITY REMIXES"))
        self.assertFalse(is_remix_release_name("Clarity"))
        self.assertFalse(is_remix_release_name("Clarity (Deluxe Edition)"))

    def test_non_remix_skips_remixes_single(self):
        tracks = [
            _track("Clarity (Remixes)", "single"),
            _track("Clarity (BUNT. Remix) [feat. Foxes] - Single", "single"),
            _track("Clarity", "album"),
        ]
        picked = pick_album_from_tracks(tracks, single=True, remix=False)
        self.assertIsNone(picked)
        picked_album = pick_album_from_tracks(tracks, single=False, remix=False)
        self.assertEqual(picked_album["name"], "Clarity")

    def test_remix_keeps_remixes_single(self):
        tracks = [
            _track("Clarity (Remixes)", "single"),
            _track("Clarity", "album"),
        ]
        picked = pick_album_from_tracks(tracks, single=True, remix=True)
        self.assertEqual(picked["name"], "Clarity (Remixes)")


@pytest.mark.xdist_group(name="spotify")
class SpotifyTests(TestCase):
    token = None

    @classmethod
    def setUpClass(cls):
        cls.token = get_token()

    def test_hold_my_hand_album(self):
        # Don't get single art, should get album art for nolimit
        url = get_art_url(
            self.token, "hold my hand", "knock2", single=False, is_album=False
        )
        with open("test/test_art/knock2_nolimit.jpg", "rb") as f:
            expected = f.read()
        actual = requests.get(url).content
        delta = image_difference(expected, actual)
        self.assertLessEqual(delta, 2, f"Expected <= 2, got {delta}")

    def test_zedd_clarity_avoids_remixes_ep(self):
        try:
            url = get_art_url(
                self.token, "Clarity", "Zedd", single=True, is_album=False, remix=False
            )
        except ValueError:
            url = get_art_url(
                self.token, "Clarity", "Zedd", single=False, is_album=False, remix=False
            )
        actual = requests.get(url).content
        with open("test/test_art/zedd_clarity.jpg", "rb") as f:
            expected = f.read()
        with open("test/test_art/zedd_clarity_remixes.jpg", "rb") as f:
            remixes = f.read()
        self.assertLessEqual(image_difference(expected, actual), 2)
        self.assertGreaterEqual(image_difference(remixes, actual), 10)

    def test_hold_my_hand_single(self):
        # Do get single art, should get hold my hand specific art
        url = get_art_url(
            self.token, "hold my hand", "knock2", single=True, is_album=False
        )
        with open("test/test_art/knock2_hold_my_hand.jpg", "rb") as f:
            expected = f.read()
        actual = requests.get(url).content
        delta = image_difference(expected, actual)
        self.assertLessEqual(delta, 2, f"Expected <= 2, got {delta}")

    def test_single_and_album(self):
        # It makes no sense to request the single art for an album, this should raise an exception
        with self.assertRaises(ValueError):
            get_art_url(
                self.token, "hold my hand", "knock2", single=True, is_album=True
            )

    def test_incorrect_album_title(self):
        # hold my hand is a song and not an album, so if we request an album called "hold my hand" it shouldn't work
        with self.assertRaises(ValueError):
            get_art_url(
                self.token, "hold my hand", "knock2", single=False, is_album=True
            )

    def test_lose_my_mind(self):
        url = get_art_url(
            self.token,
            "Calling (Lose My Mind)",
            "Sebastian Ingrosso, Alesso, Ryan Tedder",
            single=True,
            is_album=False,
        )
        with open("test/test_art/ingrosso_calling.jpg", "rb") as f:
            expected = f.read()
        actual = requests.get(url).content
        delta = image_difference(expected, actual)
        self.assertLessEqual(delta, 2, f"Expected <= 2, got {delta}")

    def test_push(self):
        url = get_art_url(
            self.token,
            "Push",
            "Hamdi, Taichu, OFFAIAH, Skrillex",
            single=True,
            is_album=False,
        )
        with open("test/test_art/skrillex_push.jpg", "rb") as f:
            expected = f.read()
        actual = requests.get(url).content
        delta = image_difference(expected, actual)
        self.assertLessEqual(delta, 2, f"Expected <= 2, got {delta}")

    def test_cli_search_title_only(self):
        results = tool_search_spotify(self.token, title="shelter")

        self.assertGreater(len(results), 0)

        first_result = results[0]
        self.assertIn("name", first_result)
        self.assertIn("id", first_result)
        self.assertIn("artists", first_result)
        self.assertIn("album", first_result)

    def test_cli_search_artist_only(self):
        results = tool_search_spotify(self.token, artist="seven lions")

        self.assertGreater(len(results), 0)

        first_result = results[0]
        self.assertIn("name", first_result)
        self.assertIn("id", first_result)
        self.assertEqual(first_result["id"], "6fcTRFpz0yH79qSKfof7lp")

    def test_cli_search_album_only(self):
        results = tool_search_spotify(self.token, album="Midnight Memories")

        self.assertGreater(len(results), 0)

        first_result = results[0]
        self.assertIn("name", first_result)
        self.assertIn("id", first_result)
        self.assertIn("artists", first_result)
        self.assertTrue(first_result["name"].startswith("Midnight Memories"))
        self.assertEqual(first_result["artists"][0]["name"], "One Direction")

    def test_cli_search_title_and_artist(self):
        results = tool_search_spotify(
            self.token, title="higher love", artist="jason ross"
        )

        self.assertGreater(len(results), 0)

        first_result = results[0]
        self.assertIn("name", first_result)
        self.assertIn("id", first_result)
        self.assertIn("artists", first_result)
        self.assertIn("album", first_result)
        self.assertIn("higher", first_result["name"].lower())

    def test_cli_search_title_and_album(self):
        results = tool_search_spotify(
            self.token, title="fellow feeling", album="worlds"
        )

        self.assertGreater(len(results), 0)

        first_result = results[0]
        self.assertIn("name", first_result)
        self.assertIn("id", first_result)
        self.assertIn("artists", first_result)
        self.assertIn("album", first_result)
        self.assertEqual(first_result["name"], "Fellow Feeling")
        self.assertEqual(first_result["id"], "2JgbGCxtzRp6wL5H1DgxV7")

    def test_cli_search_artist_and_album(self):
        results = tool_search_spotify(
            self.token, artist="illenium", album="ascend", limit=3
        )

        self.assertGreaterEqual(len(results), 3)

        album_names = [result["name"] for result in results]
        self.assertIn("ASCEND", album_names)

        ascend_result = next(r for r in results if r["name"] == "ASCEND")
        self.assertIn("id", ascend_result)
        self.assertIn("artists", ascend_result)
        self.assertEqual(ascend_result["id"], "60xcVwuQJAOyu11xf9mObS")

    def test_cli_search_all_params(self):
        results = tool_search_spotify(
            self.token, artist="madeon", title="finale", album="adventure"
        )

        self.assertGreater(len(results), 0)

        first_result = results[0]
        self.assertIn("name", first_result)
        self.assertIn("id", first_result)
        self.assertIn("artists", first_result)
        self.assertIn("album", first_result)
        self.assertIn("finale", first_result["name"].lower())

        artist_names = [artist["name"].lower() for artist in first_result["artists"]]
        self.assertTrue(any("madeon" in name for name in artist_names))

    def test_compact_output(self):
        results = tool_search_spotify(self.token, artist="illenium", album="ascend")

        compact_output = format_compact(results)
        json_output = json.dumps(results, indent=2)

        self.assertLess(len(compact_output), len(json_output))
        self.assertIn("ID:", compact_output)
        self.assertIn("Name:", compact_output)
        self.assertIn("ASCEND", compact_output)

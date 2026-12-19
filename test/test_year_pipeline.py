import os
import shutil
import tempfile
from unittest import TestCase
from unittest.mock import patch

from album_search import Album
from file_metadata import (
    NoTagError,
    get_album_title,
    get_year,
    set_album_title,
    set_artist,
    set_song_title,
    set_year,
)
from soundscrape import process_dir, process_file


class TestYearPipeline(TestCase):
    def test_process_dir_flac_title_artist_only_writes_year(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "clarity.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "Zedd")
            set_song_title(song, "Clarity")

            looked_up = Album(title="Clarity", single=True, year=2012)
            with (
                patch("soundscrape.identify_album", return_value=looked_up) as lookup,
                patch("soundscrape.search_cover_art_by_text", return_value=None),
                patch("soundscrape.search_cover_art_soundcloud", return_value=None),
            ):
                process_dir(
                    temp_dir,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=False,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            self.assertEqual(get_year(output), 2012)
            self.assertEqual(get_album_title(output), "Clarity")
            lookup.assert_called_once_with("Zedd", "Clarity")

    def test_process_dir_mp3_title_artist_only_writes_year(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "clarity.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Zedd")
            set_song_title(song, "Clarity")

            looked_up = Album(title="Clarity", single=True, year=2012)
            with (
                patch("soundscrape.identify_album", return_value=looked_up) as lookup,
                patch("soundscrape.search_cover_art_by_text", return_value=None),
                patch("soundscrape.search_cover_art_soundcloud", return_value=None),
            ):
                process_dir(
                    temp_dir,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=False,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            self.assertEqual(get_year(output), 2012)
            self.assertEqual(get_album_title(output), "Clarity")
            lookup.assert_called_once_with("Zedd", "Clarity")

    def test_process_file_flac_title_artist_only_writes_year(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "clarity.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "Zedd")
            set_song_title(song, "Clarity")

            looked_up = Album(title="Clarity", single=True, year=2012)
            with (
                patch("soundscrape.identify_album", return_value=looked_up) as lookup,
                patch("soundscrape.search_cover_art_by_text", return_value=None),
                patch("soundscrape.search_cover_art_soundcloud", return_value=None),
            ):
                process_file(
                    song,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            self.assertEqual(get_year(output), 2012)
            self.assertEqual(get_album_title(output), "Clarity")
            lookup.assert_called_once_with("Zedd", "Clarity")

    def test_process_dir_lookup_failure_does_not_crash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "clarity.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "Zedd")
            set_song_title(song, "Clarity")

            with (
                patch(
                    "soundscrape.identify_album",
                    side_effect=ValueError("bad album parse"),
                ),
                patch("soundscrape.search_cover_art_by_text", return_value=None),
                patch("soundscrape.search_cover_art_soundcloud", return_value=None),
            ):
                process_dir(
                    temp_dir,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=False,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            with self.assertRaises(NoTagError):
                get_year(output)
            self.assertEqual(get_album_title(output), "Clarity")

    def test_process_dir_preserves_existing_year(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "clarity.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "Zedd")
            set_song_title(song, "Clarity")
            set_album_title(song, "Clarity")
            set_year(song, 2012)

            with (
                patch("soundscrape.identify_album") as lookup,
                patch("soundscrape.search_cover_art_by_text", return_value=None),
                patch("soundscrape.search_cover_art_soundcloud", return_value=None),
            ):
                process_dir(
                    temp_dir,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=False,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            self.assertEqual(get_year(output), 2012)
            lookup.assert_not_called()

    def test_process_dir_skip_web_does_not_lookup_year(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "clarity.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "Zedd")
            set_song_title(song, "Clarity")

            with patch("soundscrape.identify_album") as lookup:
                process_dir(
                    temp_dir,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=True,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            with self.assertRaises(NoTagError):
                get_year(output)
            self.assertEqual(get_album_title(output), "Clarity")
            lookup.assert_not_called()

    def test_process_dir_missing_album_uses_looked_up_album_title(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "fast_n_slow.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "knock2")
            set_song_title(song, "fast n slow")

            looked_up = Album(title="nolimit", single=False, year=2025)
            with (
                patch("soundscrape.identify_album", return_value=looked_up),
                patch("soundscrape.search_cover_art_by_text", return_value=None),
                patch("soundscrape.search_cover_art_soundcloud", return_value=None),
            ):
                process_dir(
                    temp_dir,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=False,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            self.assertEqual(get_year(output), 2025)
            self.assertEqual(get_album_title(output), "nolimit")

    def test_process_dir_missing_year_with_album_still_looks_up(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            song = os.path.join(temp_dir, "clarity.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Zedd")
            set_song_title(song, "Clarity")
            set_album_title(song, "Clarity")

            looked_up = Album(title="Clarity", single=True, year=2012)
            with (
                patch("soundscrape.identify_album", return_value=looked_up) as lookup,
                patch("soundscrape.search_cover_art_by_text", return_value=None),
                patch("soundscrape.search_cover_art_soundcloud", return_value=None),
            ):
                process_dir(
                    temp_dir,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=False,
                )

            output = os.path.join(temp_dir, os.listdir(temp_dir)[0])
            self.assertEqual(get_year(output), 2012)
            self.assertEqual(get_album_title(output), "Clarity")
            lookup.assert_called_once_with("Zedd", "Clarity")

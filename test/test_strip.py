import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from unittest import TestCase

from mutagen import File as MutagenFile

from file_metadata import (
    NoTagError,
    get_album_artist,
    get_album_title,
    get_artist,
    get_cover_art,
    get_lyrics,
    get_remixer,
    get_song_title,
    get_year,
    set_album_artist,
    set_album_title,
    set_artist,
    set_cover_art,
    set_lyrics,
    set_remixer,
    set_song_title,
    set_year,
)
from soundscrape import sanitize_filename, strip_file, strip_path


MISSING_SECRETS = "/tmp/soundscrape-no-such-secrets.yaml"


def run_cli(args, env_extra=None):
    env = os.environ.copy()
    env["PYTHONPATH"] = os.getcwd()
    if env_extra is not None:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "soundscrape.py", *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def audio_length(path):
    audio = MutagenFile(path)
    return float(audio.info.length)


def fill_tags(path):
    set_artist(path, "Porter Robinson; Madeon")
    set_album_artist(path, "Porter Robinson")
    set_song_title(path, "Shelter (feat. Madeon)")
    set_album_title(path, "Worlds")
    set_remixer(path, "Porter Robinson")
    set_year(path, 2014)
    set_lyrics(path, "Hello lyrics")
    with open("test/cat.jpg", "rb") as f:
        art = f.read()
    set_cover_art(path, art)
    return art


def assert_fully_stripped(test, path):
    audio = MutagenFile(path)
    test.assertIsNotNone(audio)
    test.assertTrue(audio.tags is None or len(audio.tags) == 0)
    if hasattr(audio, "pictures"):
        test.assertEqual(len(audio.pictures), 0)
    with test.assertRaises(NoTagError):
        get_artist(path)
    with test.assertRaises(NoTagError):
        get_song_title(path)
    with test.assertRaises(NoTagError):
        get_album_title(path)
    with test.assertRaises(NoTagError):
        get_album_artist(path)
    with test.assertRaises(NoTagError):
        get_year(path)
    with test.assertRaises(NoTagError):
        get_lyrics(path)
    with test.assertRaises(NoTagError):
        get_cover_art(path)
    with test.assertRaises(NoTagError):
        get_remixer(path)


class StripSingleFileTests(TestCase):
    def test_strip_mp3_removes_tags_lyrics_art_and_renames(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "raw.mp3")
            shutil.copy("test/nothing.mp3", song)
            fill_tags(song)
            before_length = audio_length(song)
            code = strip_file(song)
            self.assertEqual(code, 0)
            dest = os.path.join(
                temp, "Porter Robinson; Madeon - Shelter (feat. Madeon).mp3"
            )
            self.assertTrue(os.path.isfile(dest))
            self.assertFalse(os.path.exists(song))
            assert_fully_stripped(self, dest)
            self.assertAlmostEqual(audio_length(dest), before_length, places=3)

    def test_strip_flac_removes_tags_lyrics_art_and_renames(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "raw.flac")
            shutil.copy("test/nothing.flac", song)
            fill_tags(song)
            before_length = audio_length(song)
            code = strip_file(song)
            self.assertEqual(code, 0)
            dest = os.path.join(
                temp, "Porter Robinson; Madeon - Shelter (feat. Madeon).flac"
            )
            self.assertTrue(os.path.isfile(dest))
            self.assertFalse(os.path.exists(song))
            assert_fully_stripped(self, dest)
            self.assertAlmostEqual(audio_length(dest), before_length, places=3)

    def test_strip_yeet_mp3_via_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "yeet.mp3")
            shutil.copy("test/yeet.mp3", song)
            before_length = audio_length(song)
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            dest = os.path.join(temp, "Artist Two - Song Two.mp3")
            self.assertTrue(os.path.isfile(dest))
            self.assertFalse(os.path.exists(song))
            assert_fully_stripped(self, dest)
            self.assertAlmostEqual(audio_length(dest), before_length, places=3)

    def test_strip_yeet_flac_via_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "yeet.flac")
            shutil.copy("test/yeet.flac", song)
            artist = get_artist(song)
            title = get_song_title(song)
            before_length = audio_length(song)
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 0, result.stderr)
            dest = os.path.join(
                temp, sanitize_filename(artist + " - " + title) + ".flac"
            )
            self.assertTrue(os.path.isfile(dest))
            self.assertFalse(os.path.exists(song))
            assert_fully_stripped(self, dest)
            self.assertAlmostEqual(audio_length(dest), before_length, places=3)


class StripDirectoryTests(TestCase):
    def test_strip_directory_audio_files_leaves_non_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            mp3 = os.path.join(temp, "a.mp3")
            flac = os.path.join(temp, "b.flac")
            notes = os.path.join(temp, "notes.txt")
            junk = os.path.join(temp, "cover.jpg")
            shutil.copy("test/nothing.mp3", mp3)
            shutil.copy("test/nothing.flac", flac)
            set_artist(mp3, "Knock2")
            set_song_title(mp3, "nolimit")
            set_artist(flac, "Porter Robinson")
            set_song_title(flac, "Shelter")
            with open(notes, "w", encoding="utf-8") as f:
                f.write("leave me alone")
            shutil.copy("test/cat.jpg", junk)
            notes_before = open(notes, "rb").read()
            junk_before = open(junk, "rb").read()
            result = run_cli(["--strip", temp])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(os.path.exists(mp3))
            self.assertFalse(os.path.exists(flac))
            dest_mp3 = os.path.join(temp, "Knock2 - nolimit.mp3")
            dest_flac = os.path.join(temp, "Porter Robinson - Shelter.flac")
            self.assertTrue(os.path.isfile(dest_mp3))
            self.assertTrue(os.path.isfile(dest_flac))
            assert_fully_stripped(self, dest_mp3)
            assert_fully_stripped(self, dest_flac)
            self.assertEqual(open(notes, "rb").read(), notes_before)
            self.assertEqual(open(junk, "rb").read(), junk_before)
            self.assertEqual(
                sorted(os.listdir(temp)),
                [
                    "Knock2 - nolimit.mp3",
                    "Porter Robinson - Shelter.flac",
                    "cover.jpg",
                    "notes.txt",
                ],
            )


class StripFilenameEdgeCaseTests(TestCase):
    def test_sanitizes_illegal_filename_characters(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", song)
            artist = 'A<B>C:D"E/F\\G|H?I*J'
            title = "K\nL"
            set_artist(song, artist)
            set_song_title(song, title)
            code = strip_file(song)
            self.assertEqual(code, 0)
            expected = sanitize_filename(artist + " - " + title) + ".mp3"
            self.assertEqual(os.listdir(temp), [expected])
            self.assertFalse(os.path.isdir(os.path.join(temp, "E")))
            assert_fully_stripped(self, os.path.join(temp, expected))

    def test_already_correctly_named_file_strips_without_rename_error(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Knock2 - nolimit.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Knock2")
            set_song_title(song, "nolimit")
            set_lyrics(song, "words")
            with open("test/cat.jpg", "rb") as f:
                set_cover_art(song, f.read())
            before = os.listdir(temp)
            code = strip_file(song)
            self.assertEqual(code, 0)
            self.assertEqual(os.listdir(temp), before)
            self.assertTrue(os.path.isfile(song))
            assert_fully_stripped(self, song)

    def test_filename_collision_does_not_overwrite_or_strip(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "raw.mp3")
            blocker = os.path.join(temp, "Knock2 - nolimit.mp3")
            shutil.copy("test/nothing.mp3", song)
            shutil.copy("test/yeet.mp3", blocker)
            set_artist(song, "Knock2")
            set_song_title(song, "nolimit")
            set_lyrics(song, "keep me")
            with open("test/cat.jpg", "rb") as f:
                art = f.read()
            set_cover_art(song, art)
            blocker_hash = hashlib.sha256(open(blocker, "rb").read()).hexdigest()
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 5, result.stderr)
            self.assertEqual(
                json.loads(result.stdout),
                {
                    "error": "filename_collision",
                    "message": "destination already exists: Knock2 - nolimit.mp3",
                },
            )
            self.assertTrue(os.path.isfile(song))
            self.assertEqual(get_artist(song), "Knock2")
            self.assertEqual(get_song_title(song), "nolimit")
            self.assertEqual(get_lyrics(song), "keep me")
            self.assertEqual(get_cover_art(song), art)
            self.assertEqual(
                hashlib.sha256(open(blocker, "rb").read()).hexdigest(), blocker_hash
            )

    def test_missing_artist_and_title_exits_3_without_changing_file(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "blank.mp3")
            shutil.copy("test/nothing.mp3", song)
            before = hashlib.sha256(open(song, "rb").read()).hexdigest()
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing artist and title"},
            )
            self.assertEqual(
                hashlib.sha256(open(song, "rb").read()).hexdigest(), before
            )
            self.assertEqual(os.listdir(temp), ["blank.mp3"])

    def test_missing_only_artist_exits_3_without_changing_file(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.flac")
            shutil.copy("test/nothing.flac", song)
            set_song_title(song, "nolimit")
            before = hashlib.sha256(open(song, "rb").read()).hexdigest()
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing artist"},
            )
            self.assertEqual(
                hashlib.sha256(open(song, "rb").read()).hexdigest(), before
            )
            self.assertEqual(get_song_title(song), "nolimit")

    def test_missing_only_title_exits_3_without_changing_file(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Knock2")
            before = hashlib.sha256(open(song, "rb").read()).hexdigest()
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing title"},
            )
            self.assertEqual(
                hashlib.sha256(open(song, "rb").read()).hexdigest(), before
            )
            self.assertEqual(get_artist(song), "Knock2")

    def test_blank_artist_and_title_treated_as_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "   ")
            set_song_title(song, "   ")
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing artist and title"},
            )
            self.assertEqual(os.listdir(temp), ["song.mp3"])


class StripCliTests(TestCase):
    def test_help_documents_strip(self):
        result = run_cli(["--help"])
        self.assertEqual(result.returncode, 0)
        self.assertIn("soundscrape --strip <file.mp3|file.flac|dir>", result.stdout)

    def test_strip_without_path_prints_usage(self):
        result = run_cli(["--strip"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Usage: soundscrape --strip", result.stdout)

    def test_strip_does_not_read_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Knock2")
            set_song_title(song, "nolimit")
            env = {"SOUNDSCRAPE_SECRETS_PATH": MISSING_SECRETS}
            result = run_cli(["--strip", song], env_extra=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(MISSING_SECRETS, result.stderr)
            self.assertNotIn(MISSING_SECRETS, result.stdout)
            self.assertNotIn("Traceback", result.stderr)
            dest = os.path.join(temp, "Knock2 - nolimit.mp3")
            self.assertTrue(os.path.isfile(dest))
            assert_fully_stripped(self, dest)

    def test_strip_directory_does_not_read_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "Knock2")
            set_song_title(song, "nolimit")
            env = {"SOUNDSCRAPE_SECRETS_PATH": MISSING_SECRETS}
            result = run_cli(["--strip", temp], env_extra=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(MISSING_SECRETS, result.stderr)
            self.assertTrue(os.path.isfile(os.path.join(temp, "Knock2 - nolimit.flac")))

    def test_unsupported_extension_exits_4(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "notes.txt")
            with open(song, "w", encoding="utf-8") as f:
                f.write("not a song")
            result = run_cli(["--strip", song])
            self.assertEqual(result.returncode, 4)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "unsupported_or_corrupt", "message": "unsupported file type"},
            )

    def test_strip_path_directory_helper(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "x.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "A")
            set_song_title(song, "B")
            code = strip_path(temp)
            self.assertEqual(code, 0)
            self.assertTrue(os.path.isfile(os.path.join(temp, "A - B.mp3")))

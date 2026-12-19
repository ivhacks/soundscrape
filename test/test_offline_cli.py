import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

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
from soundscrape import cli, process_dir


MISSING_SECRETS = "/tmp/soundscrape-no-such-secrets.yaml"

PARSE_KEYS = [
    "version",
    "format",
    "artist",
    "title",
    "album",
    "album_artist",
    "year",
    "cleaned_artist",
    "artists",
    "cleaned_title",
    "features",
    "remixers",
    "mix",
    "version_text",
    "has_cover",
    "duration_s",
]

DUMP_KEYS = [
    "output_name",
    "artist",
    "album_artist",
    "title",
    "album",
    "remixer",
    "year",
    "lyrics",
    "has_cover",
    "cover_mime",
]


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


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        digest.update(f.read())
    return digest.hexdigest()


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


def assert_filled_tags(test, path, art):
    test.assertEqual(get_artist(path), "Porter Robinson; Madeon")
    test.assertEqual(get_album_artist(path), "Porter Robinson")
    test.assertEqual(get_song_title(path), "Shelter (feat. Madeon)")
    test.assertEqual(get_album_title(path), "Worlds")
    test.assertEqual(get_remixer(path), "Porter Robinson")
    test.assertEqual(get_year(path), 2014)
    test.assertEqual(get_lyrics(path), "Hello lyrics")
    test.assertEqual(get_cover_art(path), art)


class ParseOnlyTests(TestCase):
    def test_yeet_mp3(self):
        before = file_hash("test/yeet.mp3")
        result = run_cli(["--parse-only", "test/yeet.mp3"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(file_hash("test/yeet.mp3"), before)
        payload = json.loads(result.stdout)
        self.assertEqual(list(payload.keys()), PARSE_KEYS)
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["format"], "mp3")
        self.assertEqual(payload["artist"], "Artist Two")
        self.assertEqual(payload["title"], "Song Two")
        self.assertEqual(payload["album"], "Album Two")
        self.assertEqual(payload["album_artist"], "Album Artist Two")
        self.assertEqual(payload["year"], 2025)
        self.assertEqual(payload["cleaned_artist"], "Artist Two")
        self.assertEqual(payload["artists"], ["Artist Two"])
        self.assertEqual(payload["cleaned_title"], "Song Two")
        self.assertEqual(payload["features"], [])
        self.assertEqual(payload["remixers"], [])
        self.assertEqual(payload["mix"], "")
        self.assertEqual(payload["version_text"], "")
        self.assertTrue(payload["has_cover"])
        audio = MutagenFile("test/yeet.mp3")
        self.assertAlmostEqual(
            payload["duration_s"], round(float(audio.info.length), 3)
        )
        self.assertGreater(payload["duration_s"], 0)

    def test_yeet_flac(self):
        result = run_cli(["--parse-only", "test/yeet.flac"])
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["format"], "flac")
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["artist"], get_artist("test/yeet.flac"))
        self.assertEqual(payload["title"], get_song_title("test/yeet.flac"))
        self.assertIsInstance(payload["artists"], list)
        self.assertIsInstance(payload["duration_s"], float)
        self.assertGreater(payload["duration_s"], 0)

    def test_mp3_remix_feature_and_mix(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "shelter.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Porter Robinson; Madeon")
            set_song_title(
                song, "Shelter (feat. Madeon) (Porter Robinson Remix) [Extended Mix]"
            )
            set_album_title(song, "Worlds")
            set_album_artist(song, "Porter Robinson")
            set_year(song, 2014)
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["format"], "mp3")
            self.assertEqual(payload["artist"], "Porter Robinson; Madeon")
            self.assertEqual(
                payload["title"],
                "Shelter (feat. Madeon) (Porter Robinson Remix) [Extended Mix]",
            )
            self.assertEqual(payload["album"], "Worlds")
            self.assertEqual(payload["album_artist"], "Porter Robinson")
            self.assertEqual(payload["year"], 2014)
            self.assertEqual(payload["cleaned_artist"], "Porter Robinson Madeon")
            self.assertEqual(payload["artists"], ["Porter Robinson", "Madeon"])
            self.assertEqual(payload["cleaned_title"], "Shelter")
            self.assertEqual(payload["features"], ["Madeon"])
            self.assertEqual(payload["remixers"], ["Porter Robinson"])
            self.assertEqual(payload["mix"], "Extended Mix")
            self.assertEqual(
                payload["version_text"],
                "(feat. Madeon) (Porter Robinson Remix) [Extended Mix]",
            )
            self.assertFalse(payload["has_cover"])

    def test_flac_remix_feature_and_mix(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "shelter.flac")
            shutil.copy("test/nothing.flac", song)
            set_artist(song, "Porter Robinson; Madeon")
            set_song_title(
                song, "Shelter (feat. Madeon) (Porter Robinson Remix) [Extended Mix]"
            )
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["format"], "flac")
            self.assertEqual(payload["cleaned_title"], "Shelter")
            self.assertEqual(payload["features"], ["Madeon"])
            self.assertEqual(payload["remixers"], ["Porter Robinson"])
            self.assertEqual(payload["mix"], "Extended Mix")
            self.assertIsNone(payload["album"])
            self.assertIsNone(payload["year"])
            self.assertFalse(payload["has_cover"])

    def test_unicode_artist_and_title(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Désirée")
            set_song_title(song, "Café")
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["artist"], "Désirée")
            self.assertEqual(payload["title"], "Café")
            self.assertIn("Désirée", result.stdout)

    def test_missing_tags_mp3_exits_3(self):
        result = run_cli(["--parse-only", "test/nothing.mp3"])
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {"error": "no_tags", "message": "missing artist and title"},
        )

    def test_missing_tags_flac_exits_3(self):
        result = run_cli(["--parse-only", "test/nothing.flac"])
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {"error": "no_tags", "message": "missing artist and title"},
        )

    def test_missing_only_title_exits_3(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Knock2")
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing title"},
            )

    def test_missing_only_artist_exits_3(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.flac")
            shutil.copy("test/nothing.flac", song)
            set_song_title(song, "nolimit")
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing artist"},
            )

    def test_filename_fallback_mp3(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Porter Robinson - Shelter (feat. Madeon).mp3")
            shutil.copy("test/nothing.mp3", song)
            before = os.listdir(temp)
            before_hash = file_hash(song)
            result = run_cli(["--parse-only", song, "--filename-fallback"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(os.listdir(temp), before)
            self.assertEqual(file_hash(song), before_hash)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["artist"], "Porter Robinson")
            self.assertEqual(payload["title"], "Shelter (feat. Madeon)")
            self.assertEqual(payload["cleaned_title"], "Shelter")
            self.assertEqual(payload["features"], ["Madeon"])
            self.assertEqual(payload["artists"], ["Porter Robinson"])
            self.assertIsNone(payload["album"])
            self.assertIsNone(payload["album_artist"])
            self.assertIsNone(payload["year"])
            self.assertFalse(payload["has_cover"])

    def test_filename_fallback_flac(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Knock2 - nolimit Explicit.flac")
            shutil.copy("test/nothing.flac", song)
            result = run_cli(["--filename-fallback", "--parse-only", song])
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["format"], "flac")
            self.assertEqual(payload["artist"], "Knock2")
            self.assertEqual(payload["title"], "nolimit Explicit")
            self.assertEqual(payload["cleaned_title"], "nolimit")

    def test_filename_fallback_fills_only_missing_title(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Wrong Artist - nolimit Explicit.mp3")
            shutil.copy("test/nothing.mp3", song)
            set_artist(song, "Knock2")
            result = run_cli(["--parse-only", song, "--filename-fallback"])
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["artist"], "Knock2")
            self.assertEqual(payload["title"], "nolimit Explicit")
            self.assertEqual(payload["cleaned_title"], "nolimit")

    def test_filename_fallback_keeps_existing_tags(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Other Person - Other Song.mp3")
            shutil.copy("test/yeet.mp3", song)
            result = run_cli(["--parse-only", song, "--filename-fallback"])
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["artist"], "Artist Two")
            self.assertEqual(payload["title"], "Song Two")

    def test_filename_fallback_without_separator_exits_3(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Shelter.mp3")
            shutil.copy("test/nothing.mp3", song)
            result = run_cli(["--parse-only", song, "--filename-fallback"])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing artist and title"},
            )

    def test_filename_without_fallback_still_exits_3(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Porter Robinson - Shelter.mp3")
            shutil.copy("test/nothing.mp3", song)
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 3)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "no_tags", "message": "missing artist and title"},
            )

    def test_unsupported_extension_exits_4(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "notes.txt")
            with open(song, "w", encoding="utf-8") as f:
                f.write("not a song")
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 4)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "unsupported_or_corrupt", "message": "unsupported file type"},
            )

    def test_wav_extension_exits_4(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.wav")
            shutil.copy("test/yeet.mp3", song)
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 4)
            self.assertEqual(
                json.loads(result.stdout),
                {"error": "unsupported_or_corrupt", "message": "unsupported file type"},
            )

    def test_corrupt_mp3_exits_4(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "broken.mp3")
            with open(song, "wb") as f:
                f.write(b"")
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 4)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(
                json.loads(result.stdout),
                {
                    "error": "unsupported_or_corrupt",
                    "message": "could not read audio file",
                },
            )

    def test_corrupt_flac_exits_4(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "broken.flac")
            with open(song, "wb") as f:
                f.write(b"this is not a flac")
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 4)
            self.assertEqual(
                json.loads(result.stdout),
                {
                    "error": "unsupported_or_corrupt",
                    "message": "could not read audio file",
                },
            )

    def test_mp3_bytes_with_flac_extension_exits_4(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "actually-mp3.flac")
            shutil.copy("test/yeet.mp3", song)
            result = run_cli(["--parse-only", song])
            self.assertEqual(result.returncode, 4)
            self.assertEqual(
                json.loads(result.stdout),
                {
                    "error": "unsupported_or_corrupt",
                    "message": "could not read audio file",
                },
            )

    def test_missing_file_exits_4(self):
        result = run_cli(["--parse-only", "test/no-such-song.mp3"])
        self.assertEqual(result.returncode, 4)
        self.assertEqual(
            json.loads(result.stdout),
            {"error": "unsupported_or_corrupt", "message": "could not read audio file"},
        )


class DumpMetadataTests(TestCase):
    def test_dump_mp3_full_tags_and_cover(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Shelter.mp3")
            shutil.copy("test/nothing.mp3", song)
            art = fill_tags(song)
            before = file_hash(song)
            meta_path = os.path.join(temp, "meta.json")
            art_path = os.path.join(temp, "cover.jpg")
            result = run_cli(
                [
                    "--dump-metadata",
                    song,
                    "--out-json",
                    meta_path,
                    "--art-out",
                    art_path,
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(file_hash(song), before)
            with open(meta_path, encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(list(payload.keys()), DUMP_KEYS)
            self.assertEqual(payload["output_name"], "Shelter.mp3")
            self.assertEqual(payload["artist"], "Porter Robinson; Madeon")
            self.assertEqual(payload["album_artist"], "Porter Robinson")
            self.assertEqual(payload["title"], "Shelter (feat. Madeon)")
            self.assertEqual(payload["album"], "Worlds")
            self.assertEqual(payload["remixer"], "Porter Robinson")
            self.assertEqual(payload["year"], 2014)
            self.assertEqual(payload["lyrics"], "Hello lyrics")
            self.assertTrue(payload["has_cover"])
            self.assertEqual(payload["cover_mime"], "image/jpeg")
            with open(art_path, "rb") as f:
                self.assertEqual(f.read(), art)

    def test_dump_flac_full_tags_and_cover(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "Shelter.flac")
            shutil.copy("test/nothing.flac", song)
            art = fill_tags(song)
            meta_path = os.path.join(temp, "meta.json")
            art_path = os.path.join(temp, "cover.bin")
            result = run_cli(
                [
                    "--dump-metadata",
                    song,
                    "--art-out",
                    art_path,
                    "--out-json",
                    meta_path,
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(meta_path, encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(payload["output_name"], "Shelter.flac")
            self.assertEqual(payload["artist"], "Porter Robinson; Madeon")
            self.assertEqual(payload["remixer"], "Porter Robinson")
            self.assertEqual(payload["year"], 2014)
            self.assertEqual(payload["lyrics"], "Hello lyrics")
            self.assertTrue(payload["has_cover"])
            self.assertEqual(payload["cover_mime"], "image/jpeg")
            with open(art_path, "rb") as f:
                self.assertEqual(f.read(), art)

    def test_dump_blank_mp3_null_fields_and_no_art_file(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "blank.mp3")
            shutil.copy("test/nothing.mp3", song)
            meta_path = os.path.join(temp, "meta.json")
            art_path = os.path.join(temp, "cover.jpg")
            result = run_cli(
                [
                    "--dump-metadata",
                    song,
                    "--out-json",
                    meta_path,
                    "--art-out",
                    art_path,
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(os.path.exists(art_path))
            with open(meta_path, encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(payload["output_name"], "blank.mp3")
            self.assertIsNone(payload["artist"])
            self.assertIsNone(payload["album_artist"])
            self.assertIsNone(payload["title"])
            self.assertIsNone(payload["album"])
            self.assertIsNone(payload["remixer"])
            self.assertIsNone(payload["year"])
            self.assertIsNone(payload["lyrics"])
            self.assertFalse(payload["has_cover"])
            self.assertIsNone(payload["cover_mime"])

    def test_dump_without_art_out_writes_json_only(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "yeet.mp3")
            shutil.copy("test/yeet.mp3", song)
            meta_path = os.path.join(temp, "meta.json")
            result = run_cli(["--dump-metadata", song, "--out-json", meta_path])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sorted(os.listdir(temp)), ["meta.json", "yeet.mp3"])
            with open(meta_path, encoding="utf-8") as f:
                payload = json.load(f)
            self.assertTrue(payload["has_cover"])
            self.assertEqual(payload["cover_mime"], "image/jpeg")
            self.assertEqual(payload["artist"], "Artist Two")
            self.assertEqual(payload["title"], "Song Two")
            self.assertEqual(payload["year"], 2025)


class ApplyMetadataTests(TestCase):
    def test_round_trip_mp3_tags_and_cover(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "Shelter.mp3")
            shutil.copy("test/nothing.mp3", src)
            art = fill_tags(src)
            meta_path = os.path.join(temp, "meta.json")
            art_path = os.path.join(temp, "cover.jpg")
            dumped = run_cli(
                [
                    "--dump-metadata",
                    src,
                    "--out-json",
                    meta_path,
                    "--art-out",
                    art_path,
                ]
            )
            self.assertEqual(dumped.returncode, 0, dumped.stderr)
            blank = os.path.join(temp, "blank.mp3")
            shutil.copy("test/nothing.mp3", blank)
            blank_before = file_hash(blank)
            out = os.path.join(temp, "out")
            applied = run_cli(
                [
                    "--apply-metadata",
                    blank,
                    meta_path,
                    "--out",
                    out,
                    "--art",
                    art_path,
                ]
            )
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertNotIn("Traceback", applied.stderr)
            self.assertEqual(file_hash(blank), blank_before)
            body = json.loads(applied.stdout)
            dest = os.path.join(out, "Shelter.mp3")
            self.assertEqual(body["output_path"], dest)
            self.assertEqual(body["output_name"], "Shelter.mp3")
            self.assertTrue(os.path.isfile(dest))
            assert_filled_tags(self, dest, art)

    def test_round_trip_flac_tags_and_cover(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "Shelter.flac")
            shutil.copy("test/nothing.flac", src)
            art = fill_tags(src)
            meta_path = os.path.join(temp, "meta.json")
            art_path = os.path.join(temp, "cover.jpg")
            dumped = run_cli(
                [
                    "--dump-metadata",
                    src,
                    "--out-json",
                    meta_path,
                    "--art-out",
                    art_path,
                ]
            )
            self.assertEqual(dumped.returncode, 0, dumped.stderr)
            blank = os.path.join(temp, "blank.flac")
            shutil.copy("test/nothing.flac", blank)
            out = os.path.join(temp, "out")
            applied = run_cli(
                ["--apply-metadata", blank, meta_path, "--art", art_path, "--out", out]
            )
            self.assertEqual(applied.returncode, 0, applied.stderr)
            dest = os.path.join(out, "Shelter.flac")
            body = json.loads(applied.stdout)
            self.assertEqual(body["output_path"], dest)
            self.assertEqual(body["output_name"], "Shelter.flac")
            assert_filled_tags(self, dest, art)

    def test_sanitizes_output_name(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", src)
            meta_path = os.path.join(temp, "meta.json")
            nasty = 'A<B>C:D"E/F\\G|H?I*J\nK.mp3'
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "output_name": nasty,
                        "artist": "Porter Robinson",
                        "title": "Shelter",
                    },
                    f,
                )
            out = os.path.join(temp, "out")
            result = run_cli(["--apply-metadata", src, meta_path, "--out", out])
            self.assertEqual(result.returncode, 0, result.stderr)
            body = json.loads(result.stdout)
            self.assertEqual(body["output_name"], "A_B_C_D_E_F_G_H_I_J_K.mp3")
            dest = os.path.join(out, "A_B_C_D_E_F_G_H_I_J_K.mp3")
            self.assertEqual(body["output_path"], dest)
            self.assertEqual(os.listdir(out), ["A_B_C_D_E_F_G_H_I_J_K.mp3"])
            self.assertEqual(get_artist(dest), "Porter Robinson")
            self.assertEqual(get_song_title(dest), "Shelter")

    def test_dotdot_output_name_stays_in_out_dir(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", src)
            meta_path = os.path.join(temp, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"output_name": "..", "title": "Shelter"}, f)
            out = os.path.join(temp, "out")
            result = run_cli(["--apply-metadata", src, meta_path, "--out", out])
            self.assertEqual(result.returncode, 0, result.stderr)
            body = json.loads(result.stdout)
            self.assertEqual(body["output_name"], "track.mp3")
            self.assertEqual(body["output_path"], os.path.join(out, "track.mp3"))
            self.assertTrue(os.path.isfile(os.path.join(out, "track.mp3")))
            self.assertFalse(os.path.isfile(os.path.join(temp, "track.mp3")))

    def test_appends_extension_when_output_name_has_none(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "song.flac")
            shutil.copy("test/nothing.flac", src)
            meta_path = os.path.join(temp, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"output_name": "Shelter", "artist": "Porter Robinson"}, f)
            out = os.path.join(temp, "out")
            result = run_cli(["--apply-metadata", src, meta_path, "--out", out])
            self.assertEqual(result.returncode, 0, result.stderr)
            body = json.loads(result.stdout)
            self.assertEqual(body["output_name"], "Shelter.flac")
            self.assertTrue(os.path.isfile(os.path.join(out, "Shelter.flac")))

    def test_keeps_extension_when_output_name_has_it(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", src)
            meta_path = os.path.join(temp, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"output_name": "Shelter.mp3"}, f)
            out = os.path.join(temp, "out")
            result = run_cli(["--apply-metadata", src, meta_path, "--out", out])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["output_name"], "Shelter.mp3")
            self.assertTrue(os.path.isfile(os.path.join(out, "Shelter.mp3")))
            self.assertFalse(os.path.isfile(os.path.join(out, "Shelter.mp3.mp3")))

    def test_skips_empty_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", src)
            meta_path = os.path.join(temp, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "output_name": "Shelter.mp3",
                        "artist": "Knock2",
                        "title": "nolimit",
                        "album": None,
                        "album_artist": "",
                        "remixer": "",
                        "year": None,
                        "lyrics": "",
                    },
                    f,
                )
            out = os.path.join(temp, "out")
            result = run_cli(["--apply-metadata", src, meta_path, "--out", out])
            self.assertEqual(result.returncode, 0, result.stderr)
            dest = os.path.join(out, "Shelter.mp3")
            self.assertEqual(get_artist(dest), "Knock2")
            self.assertEqual(get_song_title(dest), "nolimit")
            with self.assertRaises(NoTagError):
                get_album_title(dest)
            with self.assertRaises(NoTagError):
                get_album_artist(dest)
            with self.assertRaises(NoTagError):
                get_remixer(dest)
            with self.assertRaises(NoTagError):
                get_year(dest)
            with self.assertRaises(NoTagError):
                get_lyrics(dest)

    def test_replaces_cover_art(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "yeet.mp3")
            shutil.copy("test/yeet.mp3", src)
            original = get_cover_art(src)
            with open("test/cat.jpg", "rb") as f:
                cat = f.read()
            self.assertNotEqual(original, cat)
            meta_path = os.path.join(temp, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"output_name": "yeet.mp3", "title": "Song Two"}, f)
            out = os.path.join(temp, "out")
            result = run_cli(
                [
                    "--apply-metadata",
                    src,
                    meta_path,
                    "--out",
                    out,
                    "--art",
                    "test/cat.jpg",
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            dest = os.path.join(out, "yeet.mp3")
            self.assertEqual(get_cover_art(dest), cat)
            self.assertEqual(get_cover_art(src), original)

    def test_without_art_leaves_existing_cover(self):
        with tempfile.TemporaryDirectory() as temp:
            src = os.path.join(temp, "yeet.mp3")
            shutil.copy("test/yeet.mp3", src)
            original = get_cover_art(src)
            meta_path = os.path.join(temp, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"output_name": "renamed.mp3", "title": "Renamed"}, f)
            out = os.path.join(temp, "out")
            result = run_cli(["--apply-metadata", src, meta_path, "--out", out])
            self.assertEqual(result.returncode, 0, result.stderr)
            dest = os.path.join(out, "renamed.mp3")
            self.assertEqual(get_song_title(dest), "Renamed")
            self.assertEqual(get_cover_art(dest), original)

    def test_apply_without_out_dir_prints_usage(self):
        result = run_cli(["--apply-metadata", "test/nothing.mp3", "meta.json"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Usage: soundscrape <file.mp3|file.flac>", result.stdout)

    def test_dump_without_out_json_prints_usage(self):
        result = run_cli(["--dump-metadata", "test/nothing.mp3"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Usage: soundscrape <file.mp3|file.flac>", result.stdout)


class OfflineCliFlagTests(TestCase):
    def test_help_lists_offline_commands(self):
        result = run_cli(["--help"])
        self.assertEqual(result.returncode, 0)
        self.assertIn(
            "soundscrape --parse-only <file> [--filename-fallback]", result.stdout
        )
        self.assertIn("--apply-metadata", result.stdout)
        self.assertIn("--dump-metadata", result.stdout)
        self.assertIn("--strip", result.stdout)
        self.assertIn("--no-lyrics", result.stdout)
        self.assertIn("--no-art-select", result.stdout)

    def test_no_lyrics_passed_to_process_file(self):
        with patch("soundscrape.process_file") as process_file:
            code = cli(["--no-lyrics", "test/yeet.mp3"])
        self.assertEqual(code, 0)
        self.assertEqual(process_file.call_count, 1)
        self.assertFalse(process_file.call_args.kwargs["embed_lyrics"])
        self.assertFalse(process_file.call_args.kwargs["no_art_select"])

    def test_no_art_select_passed_to_process_file(self):
        with patch("soundscrape.process_file") as process_file:
            code = cli(["--no-art-select", "test/yeet.mp3"])
        self.assertEqual(code, 0)
        self.assertTrue(process_file.call_args.kwargs["no_art_select"])
        self.assertTrue(process_file.call_args.kwargs["embed_lyrics"])

    def test_no_lyrics_passed_to_directory_mode(self):
        with patch("soundscrape.main") as main:
            code = cli(["--no-lyrics", "in", "out"])
        self.assertEqual(code, 0)
        self.assertFalse(main.call_args.kwargs["embed_lyrics"])
        self.assertFalse(main.call_args.kwargs["no_art_select"])

    def test_no_art_select_passed_to_directory_mode(self):
        with patch("soundscrape.main") as main:
            code = cli(["--no-art-select", "--no-lyrics", "in", "out"])
        self.assertEqual(code, 0)
        self.assertTrue(main.call_args.kwargs["no_art_select"])
        self.assertFalse(main.call_args.kwargs["embed_lyrics"])

    def test_process_dir_no_lyrics_does_not_fetch(self):
        work = tempfile.mkdtemp()
        try:
            dest = os.path.join(work, "song.mp3")
            shutil.copy2("test/yeet.mp3", dest)

            def boom(*args, **kwargs):
                raise AssertionError("lyrics were fetched")

            with patch("soundscrape.get_lyrics_genius", boom):
                process_dir(
                    work,
                    no_art_select=True,
                    embed_lyrics=False,
                    resolve_artists_with_ai=False,
                    skip_web=True,
                )
            self.assertTrue(os.path.isfile(os.path.join(work, "Song Two.mp3")))
        finally:
            shutil.rmtree(work)

    def test_process_dir_slash_does_not_make_a_directory(self):
        work = tempfile.mkdtemp()
        try:
            dest = os.path.join(work, "song.mp3")
            shutil.copy2("test/nothing.mp3", dest)
            set_artist(dest, "AC/DC")
            set_song_title(dest, "AC/DC")
            set_album_title(dest, "Back in Black")
            process_dir(
                work,
                no_art_select=True,
                embed_lyrics=False,
                resolve_artists_with_ai=False,
                skip_web=True,
            )
            self.assertEqual(os.listdir(work), ["AC_DC.mp3"])
            self.assertFalse(os.path.isdir(os.path.join(work, "AC")))
            self.assertEqual(get_song_title(os.path.join(work, "AC_DC.mp3")), "AC/DC")
        finally:
            shutil.rmtree(work)

    def test_process_dir_replaces_illegal_filename_chars(self):
        work = tempfile.mkdtemp()
        try:
            dest = os.path.join(work, "song.mp3")
            shutil.copy2("test/nothing.mp3", dest)
            title = 'A<B>C:D"E/F\\G|H?I*J\nK'
            set_artist(dest, "Porter Robinson")
            set_song_title(dest, title)
            set_album_title(dest, "Worlds")
            process_dir(
                work,
                no_art_select=True,
                embed_lyrics=False,
                resolve_artists_with_ai=False,
                skip_web=True,
            )
            self.assertEqual(os.listdir(work), ["A_B_C_D_E_F_G_H_I_J_K.mp3"])
            saved = os.path.join(work, "A_B_C_D_E_F_G_H_I_J_K.mp3")
            self.assertEqual(get_song_title(saved), title)
        finally:
            shutil.rmtree(work)


class OfflineLazySecretsTests(TestCase):
    def test_parse_only_does_not_read_secrets(self):
        env = {"SOUNDSCRAPE_SECRETS_PATH": MISSING_SECRETS}
        result = run_cli(["--parse-only", "test/yeet.mp3"], env_extra=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(MISSING_SECRETS, result.stderr)
        self.assertNotIn(MISSING_SECRETS, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(json.loads(result.stdout)["artist"], "Artist Two")

    def test_dump_metadata_does_not_read_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "yeet.mp3")
            shutil.copy("test/yeet.mp3", song)
            meta_path = os.path.join(temp, "meta.json")
            env = {"SOUNDSCRAPE_SECRETS_PATH": MISSING_SECRETS}
            result = run_cli(
                ["--dump-metadata", song, "--out-json", meta_path],
                env_extra=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(MISSING_SECRETS, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            with open(meta_path, encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(payload["title"], "Song Two")

    def test_apply_metadata_does_not_read_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            song = os.path.join(temp, "song.mp3")
            shutil.copy("test/nothing.mp3", song)
            meta_path = os.path.join(temp, "meta.json")
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "output_name": "Shelter.mp3",
                        "artist": "Porter Robinson",
                        "title": "Shelter",
                    },
                    f,
                )
            out = os.path.join(temp, "out")
            env = {"SOUNDSCRAPE_SECRETS_PATH": MISSING_SECRETS}
            result = run_cli(
                ["--apply-metadata", song, meta_path, "--out", out],
                env_extra=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(MISSING_SECRETS, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(
                get_artist(os.path.join(out, "Shelter.mp3")), "Porter Robinson"
            )

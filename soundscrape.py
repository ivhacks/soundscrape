from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
import os
import shutil
import sys
import tempfile
from typing import Dict, List

from mutagen import File as MutagenFile, MutagenError
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from PIL import Image
import requests
from selenium.common.exceptions import TimeoutException

from agentic_art_selector import pick_art_agentic
from album_search import identify_album
from art_search import search_cover_art_by_text
from artists_features import ArtistsAndFeatures, find_artists_and_features
from cover_art_select import choose_best_cover_art
from file_metadata import (
    NoTagError,
    clear_cover_art,
    copy_all_tags,
    get_album_artist,
    get_album_title,
    get_artist,
    get_cover_art,
    get_cover_mime,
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
from get_img_soundcloud import get_image_soundcloud
from google_images_search import (
    download_images,
    downselect_images,
    search_google_images,
)
from lyrics import get_lyrics_genius
from parse_and_clean import (
    clean_artist,
    clean_title,
    format_title,
    parse_artists,
    parse_features,
    parse_mix,
    parse_remixers,
    parse_version,
)
from soundcloud_search import search_cover_art_soundcloud
from stealth_driver import create_stealth_driver
from temp_host import TempHostError


HEADLESS = True

# slashes and the other characters windows and linux refuse in a file name
ILLEGAL_FILENAME_CHARS = '<>:"/\\|?*'


def sanitize_filename(name: str) -> str:
    cleaned = []
    for ch in name:
        if ord(ch) < 32 or ord(ch) == 127 or ch in ILLEGAL_FILENAME_CHARS:
            cleaned.append("_")
        else:
            cleaned.append(ch)
    result = "".join(cleaned).strip()
    if result == "" or result == "." or result == "..":
        return "track"
    return result


@dataclass
class Track:
    artists: List[str]
    title: str
    # what clean_title stripped, e.g. "(Sumant & Asdek Remix)", so search finds that version
    version: str
    features: List[str]
    remixers: List[str]
    mix: str  # e.g. "Extended Mix"
    filepath: str
    album_was_missing: bool

    def __repr__(self):
        if self.features:
            return f"{'; '.join(self.artists)} - {self.title} (feat. {', '.join(self.features)})"
        else:
            return f"{'; '.join(self.artists)} - {self.title}"


@dataclass
class Album:
    title: str
    artists: List[str]
    tracks: List[Track]
    art_choices: List[bytes]
    art_choice_hashes: List[bytes]
    chosen_art: bytes

    def __repr__(self):
        artists_str = "; ".join(self.artists)
        output = f"{self.title} by {artists_str}:\n"
        for track in self.tracks:
            output += f" - {track}\n"
        return output


def process_dir(
    output_dir: str,
    no_art_select: bool = False,
    fast_search: bool = True,
    embed_lyrics: bool = True,
    resolve_artists_with_ai: bool = True,
    skip_web: bool = False,
    credit_mode: str = "default",
    agentic: bool = False,
    soundcloud_url: str | None = None,
):
    albums: Dict[str, Album] = {}

    files = []
    for filename in os.listdir(output_dir):
        if filename.lower().endswith((".mp3", ".flac")):
            filepath = os.path.join(output_dir, filename)
            artist = get_artist(filepath)
            title = get_song_title(filepath)
            album_was_missing = False
            try:
                album_name = get_album_title(filepath)
            except NoTagError:
                # singles often ship with no album tag, and a single's album is its title
                album_was_missing = True
                album_name = clean_title(title)
                set_album_title(filepath, album_name)
            print(f"{artist} - {title} ({album_name})")
            files.append((filepath, artist, title, album_name, album_was_missing))

    def resolve_file(item):
        filepath, artist, title, album_name, album_was_missing = item
        cleaned_title = clean_title(title)
        parsed_artists = parse_artists(artist)
        parsed_features = parse_features(title)
        if credit_mode == "all_artists" or credit_mode == "all_features":
            names = []
            for n in parsed_artists + parsed_features:
                if n not in names:
                    names.append(n)
            artists_and_features = ArtistsAndFeatures(names, [])
        elif resolve_artists_with_ai:
            artists_and_features = find_artists_and_features(artist, cleaned_title)
        else:
            artists_and_features = ArtistsAndFeatures(parsed_artists, parsed_features)
        try:
            art = get_cover_art(filepath)
        except NoTagError:
            art = None
        return (
            filepath,
            album_name,
            album_was_missing,
            cleaned_title,
            parse_version(title),
            parse_remixers(title),
            parse_mix(title),
            artists_and_features,
            art,
        )

    with ThreadPoolExecutor() as pool:
        resolved_files = list(pool.map(resolve_file, files))

    for (
        filepath,
        album_name,
        album_was_missing,
        cleaned_title,
        version,
        remixers,
        mix,
        artists_and_features,
        art,
    ) in resolved_files:
        if album_name not in albums:
            albums[album_name] = Album(
                title=album_name,
                artists=[],
                tracks=[],
                art_choices=[],
                art_choice_hashes=[],
                chosen_art=b"",
            )

        albums[album_name].tracks.append(
            Track(
                artists=artists_and_features.artists,
                title=cleaned_title,
                version=version,
                features=artists_and_features.features,
                remixers=remixers,
                mix=mix,
                filepath=filepath,
                album_was_missing=album_was_missing,
            )
        )

        if art is not None:
            hash = hashlib.sha256(art).digest()
            if hash not in albums[album_name].art_choice_hashes:
                albums[album_name].art_choices.append(art)
                albums[album_name].art_choice_hashes.append(hash)

    albums_list = list(albums.values())

    if soundcloud_url is not None:
        # only passed for a single file, so there's exactly one album
        # soundcloud's TLS drops now and then, the link is the art they asked for so retry
        for attempt in range(3):
            try:
                soundcloud_art = get_image_soundcloud(soundcloud_url)
                break
            except requests.RequestException:
                if attempt == 2:
                    raise
        albums_list[0].art_choices.append(soundcloud_art)
        albums_list[0].art_choice_hashes.append(hashlib.sha256(soundcloud_art).digest())

    for album in albums_list:

        def credited_names(track):
            return track.artists + track.features

        common_artists = set(credited_names(album.tracks[0]))
        for track in album.tracks[1:]:
            common_artists = common_artists.intersection(set(credited_names(track)))

        album.artists = []
        for name in credited_names(album.tracks[0]):
            if name in common_artists and name not in album.artists:
                album.artists.append(name)
        if not album.artists:
            album.artists = ["Various Artists"]

        if credit_mode == "all_artists" or credit_mode == "all_features":
            album_leads = []
            if album.artists != ["Various Artists"]:
                album_leads = album.artists
            for track in album.tracks:
                names = []
                for n in credited_names(track):
                    if n not in names:
                        names.append(n)
                lead = []
                for n in album_leads:
                    if n in names:
                        lead.append(n)
                rest = []
                for n in names:
                    if n not in lead:
                        rest.append(n)
                if credit_mode == "all_artists":
                    track.artists = lead + rest
                    track.features = []
                elif lead:
                    track.artists = [lead[0]]
                    track.features = lead[1:] + rest
                elif names:
                    track.artists = [names[0]]
                    track.features = names[1:]

    if not skip_web:

        def fetch_text_art(album):
            search_as_album = len(album.tracks) > 1
            track = album.tracks[0]
            try:
                return search_cover_art_by_text(
                    ", ".join(album.artists),
                    track.title,
                    search_as_album,
                    remix=bool(track.remixers),
                )
            except (ValueError, requests.Timeout) as e:
                # spotify doesn't have everything (bandcamp-only singles etc) and
                # accounts.spotify.com sometimes never answers the tcp connect
                # (ConnectTimeout), the embedded art and reverse image search still
                # give us choices. http errors (bot guards, 429s) still crash loudly
                print(f"WARNING: text art search skipped for {album.title}. ({e})")
                return None

        def fetch_soundcloud_art(album):
            try:
                return search_cover_art_soundcloud(
                    ", ".join(album.artists),
                    f"{album.tracks[0].title} {album.tracks[0].version}".strip(),
                )
            except (ValueError, requests.RequestException) as e:
                # soundcloud is an extra source and its TLS drops sometimes, don't die on it
                print(
                    f"WARNING: soundcloud art search skipped for {album.title}. ({e})"
                )
                return None

        with ThreadPoolExecutor() as pool:
            text_arts = list(pool.map(fetch_text_art, albums_list))
            soundcloud_arts = list(pool.map(fetch_soundcloud_art, albums_list))
        for album, searched_art, soundcloud_art in zip(
            albums_list, text_arts, soundcloud_arts
        ):
            # first choice seeds reverse image search. remixes: soundcloud first
            # (uploads spotify lacks). everything else: spotify first so a remixes
            # ep can't poison the candidate pool for the original release.
            if album.tracks and album.tracks[0].remixers:
                ordered = [soundcloud_art, searched_art]
            else:
                ordered = [searched_art, soundcloud_art]
            for art in ordered:
                if art is None:
                    continue
                album.art_choices.append(art)
                album.art_choice_hashes.append(hashlib.sha256(art).digest())

    for album in albums_list:
        print(album)

    if not skip_web:
        albums_with_art = []
        for album in albums_list:
            if album.art_choices:
                albums_with_art.append(album)

        def reverse_search(album):
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as temp_file:
                temp_file.write(album.art_choices[0])
                temp_path = temp_file.name
            try:
                print(
                    f"Searching for similar images for {album.title}...",
                    flush=True,
                )
                return search_google_images(temp_path)
            except TempHostError as e:
                print(
                    f"WARNING: reverse image search skipped for {album.title}; "
                    f"using the cover already on the file. ({e})",
                    flush=True,
                )
                return None
            finally:
                os.unlink(temp_path)

        with ThreadPoolExecutor() as pool:
            reverse_results = list(pool.map(reverse_search, albums_with_art))

        driver = create_stealth_driver(headless=HEADLESS)
        try:
            for album, results in zip(albums_with_art, reverse_results):
                if results is None:
                    continue

                print(
                    f"Found {len(results)} reverse-image results for {album.title}",
                    flush=True,
                )

                downloaded_images = download_images(results, driver)
                print(
                    f"Downloaded {len(downloaded_images)} images for {album.title}",
                    flush=True,
                )

                all_images = album.art_choices + downloaded_images
                print(f"Downselecting cover art for {album.title}...", flush=True)
                selected_images = downselect_images(all_images, album.art_choices[0])
                print(
                    f"Kept {len(selected_images)} cover choices for {album.title}",
                    flush=True,
                )
                album.art_choices = selected_images
        finally:
            driver.quit()

    # Apply cover art for each album
    for album in albums.values():
        print(f"Applying tags/art for album {album.title}...", flush=True)
        chosen_art = None
        if album.art_choices:
            if no_art_select or skip_web:
                highest_resolution = 0
                chosen_art = album.art_choices[0]
                for artwork_bytes in album.art_choices:
                    image = Image.open(BytesIO(artwork_bytes))
                    resolution = image.width * image.height
                    if resolution > highest_resolution:
                        highest_resolution = resolution
                        chosen_art = artwork_bytes
            elif agentic:
                chosen_art = album.art_choices[pick_art_agentic(album.art_choices)]
            else:
                track = album.tracks[0]
                choice = choose_best_cover_art(
                    album.art_choices,
                    artist="; ".join(album.artists),
                    title=track.title,
                    album=album.title,
                    remix=bool(track.remixers),
                )
                print(f"Chose cover art: {choice.reason}", flush=True)
                chosen_art = album.art_choices[choice.index]

        for track in album.tracks:
            title_with_features = format_title(
                track.title, track.remixers, track.mix, track.features
            )

            print(f"Writing tags for {title_with_features}...", flush=True)

            original_extension = os.path.splitext(track.filepath)[1]
            new_filename = sanitize_filename(title_with_features) + original_extension
            new_filepath = os.path.join(os.path.dirname(track.filepath), new_filename)

            if new_filepath != track.filepath:
                os.rename(track.filepath, new_filepath)

            artist_string = "; ".join(track.artists + track.features)
            set_artist(new_filepath, artist_string)
            set_album_artist(new_filepath, "; ".join(album.artists))

            set_song_title(new_filepath, title_with_features)
            if track.remixers:
                set_remixer(new_filepath, "; ".join(track.remixers))

            needs_year = False
            try:
                get_year(new_filepath)
            except NoTagError:
                needs_year = True

            if not skip_web and (needs_year or track.album_was_missing):
                try:
                    info = identify_album(", ".join(track.artists), track.title)
                    if needs_year:
                        set_year(new_filepath, info.year)
                    if track.album_was_missing:
                        set_album_title(new_filepath, info.title)
                except ValueError as e:
                    print(
                        f"WARNING: album/year lookup skipped for {title_with_features}. ({e})",
                        flush=True,
                    )

            if embed_lyrics:
                print(
                    f"Fetching lyrics for {artist_string} - {track.title}...",
                    flush=True,
                )
                try:
                    lyrics = get_lyrics_genius(", ".join(track.artists), track.title)
                    if lyrics:
                        set_lyrics(new_filepath, lyrics)
                        print(f"Embedded lyrics for {title_with_features}", flush=True)
                except (ValueError, TimeoutException) as e:
                    print(
                        f"WARNING: lyrics skipped for {title_with_features}. ({e})",
                        flush=True,
                    )

            if chosen_art is not None:
                clear_cover_art(new_filepath)
                set_cover_art(new_filepath, chosen_art)
            print(f"Done {title_with_features}", flush=True)


def create_noaudio_files(input_path: str, output_path: str):
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input path '{input_path}' does not exist")

    if not os.path.isdir(input_path):
        raise ValueError(f"Input path '{input_path}' must be a directory")

    if os.path.exists(output_path):
        shutil.rmtree(output_path)
    os.makedirs(output_path)

    for filename in os.listdir(input_path):
        if filename.lower().endswith((".mp3", ".flac")):
            source_filepath = os.path.join(input_path, filename)
            dest_filepath = os.path.join(output_path, filename)

            if filename.lower().endswith(".mp3"):
                template_file = os.path.join("test", "nothing.mp3")
            else:
                template_file = os.path.join("test", "nothing.flac")

            shutil.copy2(template_file, dest_filepath)
            copy_all_tags(source_filepath, dest_filepath)
            print(f"Created {dest_filepath}")


def main(
    input_path: str,
    output_path: str,
    no_processing: bool = False,
    no_art_select: bool = False,
    fast_search: bool = True,
    embed_lyrics: bool = True,
    resolve_artists_with_ai: bool = True,
    skip_web: bool = False,
    credit_mode: str = "default",
    agentic: bool = False,
):
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input path '{input_path}' does not exist")

    if not os.path.isdir(input_path):
        raise ValueError(f"Input path '{input_path}' must be a directory")

    # Collect audio files from input directory
    filenames = []
    dir_list = os.listdir(input_path)
    for file in dir_list:
        if file.lower().endswith((".mp3", ".flac")):
            filenames.append(os.path.join(input_path, file))

    print("About to process the following files:")
    for filename in filenames:
        print(filename)

    # Clear the landing zone
    if os.path.exists(output_path):
        shutil.rmtree(output_path)
    os.makedirs(output_path)

    # Copy files to output location
    for filename in filenames:
        output_filename = os.path.join(output_path, os.path.basename(filename))
        shutil.copy2(filename, output_filename)

    if not no_processing:
        process_dir(
            output_path,
            no_art_select=no_art_select,
            fast_search=fast_search,
            embed_lyrics=embed_lyrics,
            resolve_artists_with_ai=resolve_artists_with_ai,
            skip_web=skip_web,
            credit_mode=credit_mode,
            agentic=agentic,
        )


def process_file(
    file_path: str,
    no_art_select: bool = False,
    fast_search: bool = True,
    embed_lyrics: bool = True,
    resolve_artists_with_ai: bool = True,
    credit_mode: str = "default",
    agentic: bool = False,
    artist: str | None = None,
    title: str | None = None,
    soundcloud_url: str | None = None,
):
    file_path = os.path.abspath(file_path)
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"File '{file_path}' does not exist")

    if not file_path.lower().endswith((".mp3", ".flac")):
        raise ValueError(f"Not an mp3/flac file: {file_path}")

    parent = os.path.dirname(file_path)
    work = tempfile.mkdtemp(prefix="soundscrape_")
    try:
        work_file = os.path.join(work, os.path.basename(file_path))
        shutil.copy2(file_path, work_file)
        # --artist/--title win over whatever tags the file has (or doesn't have)
        if artist is not None:
            set_artist(work_file, artist)
        if title is not None:
            set_song_title(work_file, title)
        process_dir(
            work,
            no_art_select=no_art_select,
            fast_search=fast_search,
            embed_lyrics=embed_lyrics,
            resolve_artists_with_ai=resolve_artists_with_ai,
            credit_mode=credit_mode,
            agentic=agentic,
            soundcloud_url=soundcloud_url,
        )

        results = []
        for name in os.listdir(work):
            if name.lower().endswith((".mp3", ".flac")):
                results.append(name)

        if not results:
            raise Exception(f"No output file produced for {file_path}")

        # if another track already owns this title filename, insert spaces before the
        # extension (e.g. "In My Head.flac" -> "In My Head .flac") instead of clobbering
        for name in results:
            dest = os.path.join(parent, name)
            stem, ext = os.path.splitext(name)
            while os.path.exists(dest) and not os.path.samefile(dest, file_path):
                stem = stem + " "
                dest = os.path.join(parent, stem + ext)
            shutil.move(os.path.join(work, name), dest)

        # original name may have changed after title cleanup
        if os.path.basename(file_path) not in results and os.path.exists(file_path):
            os.remove(file_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def print_usage():
    print("Usage: soundscrape <file.mp3|file.flac>")
    print("       soundscrape <input_dir> <output_dir>")
    print("       soundscrape --noaudio <input_dir> <output_dir>")
    print("       soundscrape --lyrics <artist> <title>")
    print("       soundscrape --parse-only <file> [--filename-fallback]")
    print(
        "       soundscrape --apply-metadata <file> <meta.json> --out <dir> [--art <image>]"
    )
    print(
        "       soundscrape --dump-metadata <file> --out-json <json> [--art-out <image>]"
    )
    print("       soundscrape --strip <file.mp3|file.flac|dir>")
    print("       optional: --all-artists  or  --all-features")
    print("       optional: --agentic (pick cover art on stdin, no GUI)")
    print("       optional: --no-art-select (highest resolution cover, no GUI)")
    print("       optional: --no-lyrics")
    print("       optional: --artist <a> --title <t> (single file only, override tags)")
    print("       optional: --soundcloud <url> (single file only, adds its cover art)")


def print_json(payload):
    print(json.dumps(payload, ensure_ascii=False))


def tag_or_none(path, getter):
    try:
        return getter(path)
    except NoTagError:
        return None


def blank(value):
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def meta_text(meta, key):
    if key not in meta:
        return None
    value = meta[key]
    if not isinstance(value, str):
        return None
    if value.strip() == "":
        return None
    return value


def audio_format_and_duration(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        kind = "mp3"
        expected_type = MP3
    elif ext == ".flac":
        kind = "flac"
        expected_type = FLAC
    else:
        return None

    try:
        audio = MutagenFile(path)
    except (MutagenError, OSError):
        return None
    if not isinstance(audio, expected_type):
        return None
    if audio.info is None or audio.info.length is None:
        return None
    return kind, round(float(audio.info.length), 3)


def parse_only(path, filename_fallback):
    ext = os.path.splitext(path)[1].lower()
    if ext != ".mp3" and ext != ".flac":
        print_json(
            {"error": "unsupported_or_corrupt", "message": "unsupported file type"}
        )
        return 4

    info = audio_format_and_duration(path)
    if info is None:
        print_json(
            {"error": "unsupported_or_corrupt", "message": "could not read audio file"}
        )
        return 4
    kind, duration_s = info

    artist = tag_or_none(path, get_artist)
    title = tag_or_none(path, get_song_title)
    if blank(artist):
        artist = None
    if blank(title):
        title = None

    if filename_fallback and (artist is None or title is None):
        stem = os.path.splitext(os.path.basename(path))[0]
        parts = stem.split(" - ", 1)
        if len(parts) == 2:
            file_artist = parts[0].strip()
            file_title = parts[1].strip()
            if artist is None and file_artist != "":
                artist = file_artist
            if title is None and file_title != "":
                title = file_title

    missing = []
    if artist is None:
        missing.append("artist")
    if title is None:
        missing.append("title")
    if missing:
        print_json({"error": "no_tags", "message": "missing " + " and ".join(missing)})
        return 3

    has_cover = tag_or_none(path, get_cover_art) is not None
    print_json(
        {
            "version": 1,
            "format": kind,
            "artist": artist,
            "title": title,
            "album": tag_or_none(path, get_album_title),
            "album_artist": tag_or_none(path, get_album_artist),
            "year": tag_or_none(path, get_year),
            "cleaned_artist": clean_artist(artist),
            "artists": parse_artists(artist),
            "cleaned_title": clean_title(title),
            "features": parse_features(title),
            "remixers": parse_remixers(title),
            "mix": parse_mix(title),
            "version_text": parse_version(title),
            "has_cover": has_cover,
            "duration_s": duration_s,
        }
    )
    return 0


def output_filename(output_name, audio_ext):
    safe = sanitize_filename(output_name)
    if audio_ext != "" and not safe.lower().endswith(audio_ext.lower()):
        safe = safe + audio_ext
    return safe


def apply_metadata(src, meta_path, out_dir, art_path):
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    output_name = meta_text(meta, "output_name")
    if output_name is None:
        raise ValueError("meta.json needs output_name")

    os.makedirs(out_dir, exist_ok=True)
    audio_ext = os.path.splitext(src)[1]
    output_name = output_filename(output_name, audio_ext)
    dest = os.path.join(out_dir, output_name)
    shutil.copy2(src, dest)

    artist = meta_text(meta, "artist")
    if artist is not None:
        set_artist(dest, artist)
    album_artist = meta_text(meta, "album_artist")
    if album_artist is not None:
        set_album_artist(dest, album_artist)
    title = meta_text(meta, "title")
    if title is not None:
        set_song_title(dest, title)
    album = meta_text(meta, "album")
    if album is not None:
        set_album_title(dest, album)
    remixer = meta_text(meta, "remixer")
    if remixer is not None:
        set_remixer(dest, remixer)
    if "year" in meta and meta["year"] is not None and meta["year"] != "":
        set_year(dest, int(meta["year"]))
    lyrics = meta_text(meta, "lyrics")
    if lyrics is not None:
        set_lyrics(dest, lyrics)

    if art_path is not None:
        clear_cover_art(dest)
        with open(art_path, "rb") as f:
            set_cover_art(dest, f.read())

    print_json({"output_path": dest, "output_name": output_name})
    return 0


def dump_metadata(path, out_json, art_out):
    cover = tag_or_none(path, get_cover_art)
    has_cover = cover is not None
    cover_mime = None
    if has_cover:
        cover_mime = get_cover_mime(path)
        if art_out is not None:
            with open(art_out, "wb") as f:
                f.write(cover)

    payload = {
        "output_name": os.path.basename(path),
        "artist": tag_or_none(path, get_artist),
        "album_artist": tag_or_none(path, get_album_artist),
        "title": tag_or_none(path, get_song_title),
        "album": tag_or_none(path, get_album_title),
        "remixer": tag_or_none(path, get_remixer),
        "year": tag_or_none(path, get_year),
        "lyrics": tag_or_none(path, get_lyrics),
        "has_cover": has_cover,
        "cover_mime": cover_mime,
    }
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
        f.write("\n")
    return 0


def strip_all_metadata(path):
    audio = MutagenFile(path)
    if audio is None:
        raise MutagenError(f"could not read audio file: {path}")
    # flac pictures live outside vorbis comments, so delete() alone leaves cover art
    if hasattr(audio, "clear_pictures"):
        audio.clear_pictures()
        audio.save()
    audio.delete()


def strip_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext != ".mp3" and ext != ".flac":
        print_json(
            {"error": "unsupported_or_corrupt", "message": "unsupported file type"}
        )
        return 4

    if not os.path.isfile(path):
        print_json(
            {"error": "unsupported_or_corrupt", "message": "could not read audio file"}
        )
        return 4

    info = audio_format_and_duration(path)
    if info is None:
        print_json(
            {"error": "unsupported_or_corrupt", "message": "could not read audio file"}
        )
        return 4

    artist = tag_or_none(path, get_artist)
    title = tag_or_none(path, get_song_title)
    if blank(artist):
        artist = None
    if blank(title):
        title = None

    missing = []
    if artist is None:
        missing.append("artist")
    if title is None:
        missing.append("title")
    if missing:
        print_json({"error": "no_tags", "message": "missing " + " and ".join(missing)})
        return 3

    assert artist is not None
    assert title is not None
    new_name = sanitize_filename(artist + " - " + title) + ext
    new_path = os.path.join(os.path.dirname(path), new_name)
    if new_path != path and os.path.exists(new_path):
        print_json(
            {
                "error": "filename_collision",
                "message": "destination already exists: " + new_name,
            }
        )
        return 5

    strip_all_metadata(path)

    if new_path != path:
        os.rename(path, new_path)

    return 0


def strip_path(path):
    if os.path.isdir(path):
        for name in os.listdir(path):
            if not name.lower().endswith((".mp3", ".flac")):
                continue
            code = strip_file(os.path.join(path, name))
            if code != 0:
                return code
        return 0

    return strip_file(path)


def cli(argv):
    if "--help" in argv or "-h" in argv:
        print_usage()
        return 0

    if len(argv) >= 1 and argv[0] == "--lyrics":
        if len(argv) < 3:
            print("Usage: soundscrape --lyrics <artist> <title>")
            print('       soundscrape --lyrics "Porter Robinson" "Goodbye To A World"')
            return 1
        artist = clean_artist(argv[1])
        title = clean_title(argv[2])
        print(get_lyrics_genius(artist, title, cache=False))
        return 0

    if len(argv) >= 1 and argv[0] == "--noaudio":
        if len(argv) < 3:
            print("Usage: soundscrape --noaudio <input_dir> <output_dir>")
            return 1
        create_noaudio_files(argv[1], argv[2])
        return 0

    if len(argv) >= 1 and argv[0] == "--strip":
        if len(argv) != 2:
            print("Usage: soundscrape --strip <file.mp3|file.flac|dir>")
            return 1
        return strip_path(argv[1])

    credit_mode = "default"
    agentic = False
    artist = None
    title = None
    soundcloud_url = None
    no_lyrics = False
    no_art_select = False
    filename_fallback = False
    parse_only_path = None
    apply_file = None
    apply_meta = None
    apply_out = None
    apply_art = None
    dump_file = None
    dump_json = None
    dump_art = None
    paths = []

    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--artist":
            artist = args.pop(0)
        elif arg == "--title":
            title = args.pop(0)
        elif arg == "--soundcloud":
            soundcloud_url = args.pop(0)
        elif arg == "--all-artists":
            if credit_mode != "default":
                print("Use only one of --all-artists or --all-features")
                return 1
            credit_mode = "all_artists"
        elif arg == "--all-features":
            if credit_mode != "default":
                print("Use only one of --all-artists or --all-features")
                return 1
            credit_mode = "all_features"
        elif arg == "--agentic":
            agentic = True
        elif arg == "--no-lyrics":
            no_lyrics = True
        elif arg == "--no-art-select":
            no_art_select = True
        elif arg == "--filename-fallback":
            filename_fallback = True
        elif arg == "--parse-only":
            if not args:
                print_usage()
                return 1
            parse_only_path = args.pop(0)
        elif arg == "--apply-metadata":
            if len(args) < 2:
                print_usage()
                return 1
            apply_file = args.pop(0)
            apply_meta = args.pop(0)
        elif arg == "--out":
            if not args:
                print_usage()
                return 1
            apply_out = args.pop(0)
        elif arg == "--art":
            if not args:
                print_usage()
                return 1
            apply_art = args.pop(0)
        elif arg == "--dump-metadata":
            if not args:
                print_usage()
                return 1
            dump_file = args.pop(0)
        elif arg == "--out-json":
            if not args:
                print_usage()
                return 1
            dump_json = args.pop(0)
        elif arg == "--art-out":
            if not args:
                print_usage()
                return 1
            dump_art = args.pop(0)
        else:
            paths.append(arg)

    chosen = 0
    if parse_only_path is not None:
        chosen = chosen + 1
    if apply_file is not None:
        chosen = chosen + 1
    if dump_file is not None:
        chosen = chosen + 1
    if chosen > 1:
        print_usage()
        return 1

    if parse_only_path is not None:
        return parse_only(parse_only_path, filename_fallback)

    if apply_file is not None:
        if apply_out is None:
            print_usage()
            return 1
        return apply_metadata(apply_file, apply_meta, apply_out, apply_art)

    if dump_file is not None:
        if dump_json is None:
            print_usage()
            return 1
        return dump_metadata(dump_file, dump_json, dump_art)

    embed_lyrics = True
    if no_lyrics:
        embed_lyrics = False

    if len(paths) == 1:
        process_file(
            paths[0],
            no_art_select=no_art_select,
            embed_lyrics=embed_lyrics,
            credit_mode=credit_mode,
            agentic=agentic,
            artist=artist,
            title=title,
            soundcloud_url=soundcloud_url,
        )
        return 0

    if len(paths) == 2 and artist is None and title is None and soundcloud_url is None:
        main(
            paths[0],
            paths[1],
            no_art_select=no_art_select,
            embed_lyrics=embed_lyrics,
            credit_mode=credit_mode,
            agentic=agentic,
        )
        return 0

    print_usage()
    return 1


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))

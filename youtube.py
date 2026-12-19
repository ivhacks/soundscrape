import argparse
from dataclasses import dataclass
import os
import re
from typing import List
from urllib.parse import parse_qs, urlparse

import requests

from file_metadata import (
    set_album_artist,
    set_album_title,
    set_artist,
    set_song_title,
    set_year,
)


# The watch page is a browser document, and Google captchas that from
# datacenter IPs. This innertube call returns the same byline.
YT_MUSIC_CLIENT_VERSION = "1.20261213.16.00"


@dataclass
class TrackMetadata:
    title: str
    artists: List[str]  # Changed from single artist to list
    featured_artists: List[str]  # New field for featured artists
    album: str
    year: int | None


def _text_from(node) -> str:
    if "simpleText" in node:
        return str(node["simpleText"]).strip()
    if "runs" in node:
        text = ""
        for run in node["runs"]:
            text = text + str(run.get("text", ""))
        return text.strip()
    if "text" in node:
        return str(node["text"]).strip()
    raise ValueError("No text in YouTube Music metadata")


def _collect_playlist_videos(obj, found):
    if isinstance(obj, dict):
        renderer = obj.get("playlistPanelVideoRenderer")
        if isinstance(renderer, dict):
            found.append(renderer)
        for value in obj.values():
            _collect_playlist_videos(value, found)
    elif isinstance(obj, list):
        for item in obj:
            _collect_playlist_videos(item, found)


def _yt_music_video(video_id: str):
    response = requests.post(
        "https://music.youtube.com/youtubei/v1/next",
        json={
            "videoId": video_id,
            "context": {
                "client": {
                    "clientName": "WEB_REMIX",
                    "clientVersion": YT_MUSIC_CLIENT_VERSION,
                }
            },
        },
        timeout=20,
    )
    response.raise_for_status()

    found = []
    _collect_playlist_videos(response.json(), found)
    for video in found:
        if video.get("videoId") == video_id:
            return video
    raise ValueError(f"No YouTube Music metadata for {video_id}")


def get_yt_music_metadata(link: str) -> TrackMetadata:
    video_ids = parse_qs(urlparse(link).query).get("v")
    if not video_ids:
        raise ValueError(f"No video id in {link}")
    video = _yt_music_video(video_ids[0])

    raw_title = _text_from(video["title"])
    byline_runs = video["longBylineText"]["runs"]

    # Byline links are the artist and album names. The other runs are the
    # separators, the year, or view counts.
    link_runs = []
    other_runs = []
    for run in byline_runs:
        if "navigationEndpoint" in run:
            link_runs.append(run)
        else:
            other_runs.append(run)

    # When album is present, it's usually the last link. With only one link,
    # youtube music often just shows the artist (views/likes, no album link).
    if len(link_runs) >= 2:
        artist_runs = link_runs[:-1]
        raw_album = _text_from(link_runs[-1])
    else:
        artist_runs = link_runs
        raw_album = raw_title

    raw_artists = []
    for run in artist_runs:
        artist_name = _text_from(run)
        # auto-generated YT Music topic channels show as "Artist - Topic"
        if artist_name.endswith(" - Topic"):
            artist_name = artist_name[: -len(" - Topic")]
        raw_artists.append(artist_name)

    year = None
    for run in other_runs:
        year_match = re.search(r"\b(\d{4})\b", _text_from(run))
        if year_match:
            year = int(year_match.group(1))
            break

    title, featured_artists, main_artist = _parse_title_and_featured(raw_title)

    # Determine artists based on whether we found featured artists in title
    if main_artist:
        # If we extracted artist from title (like "Artist ft. Featured - Song"), use that
        artists = [main_artist]
    elif featured_artists:
        # If we found featured artists in title, only use first link as main artist
        artists = [raw_artists[0]] if raw_artists else []
    else:
        # No featured artists found, so all links (except last) are likely main artists
        artists = raw_artists

    # Remove any artists from the main artists list if they appear in featured_artists
    if featured_artists:
        artists = [artist for artist in artists if artist not in featured_artists]

    # Fix album if it matches the raw title - use cleaned title instead
    if raw_album == raw_title:
        album = title
    else:
        album = raw_album

    return TrackMetadata(
        title=title,
        artists=artists,
        featured_artists=featured_artists,
        album=album,
        year=year,
    )


def _parse_title_and_featured(raw_title: str):
    """Clean title and extract featured artists with improved splitting"""
    import re

    title = raw_title
    featured_artists = []
    main_artist = None

    # Handle "Artist ft. Featured - Song Title" format first
    if " - " in title and re.search(r"\bft\.?\s", title, re.IGNORECASE):
        parts = title.split(" - ", 1)
        if len(parts) == 2:
            artist_part, title = parts[0].strip(), parts[1].strip()
            # Extract main artist and featured artists from the artist part
            feat_match = re.search(r"(.+?)\s+ft\.?\s+(.+)$", artist_part, re.IGNORECASE)
            if feat_match:
                main_artist = feat_match.group(1).strip()
                feat_text = feat_match.group(2).strip()

                # Split featured artists on commas, semicolons, and 'and'
                raw_artists = re.split(
                    r"[,;]|\s+and\s+", feat_text, flags=re.IGNORECASE
                )
                featured_artists = []
                for artist in raw_artists:
                    clean_artist = artist.strip()
                    if clean_artist:
                        featured_artists.append(clean_artist)

    # Remove common suffixes
    title = re.sub(r"\s*\(Official.*?\).*$", "", title, flags=re.IGNORECASE)
    title = re.sub(
        r"\s*\((?:Music|Lyric) Video.*?\).*$", "", title, flags=re.IGNORECASE
    )
    title = re.sub(r"\s*\(Audio\).*$", "", title, flags=re.IGNORECASE)

    # Extract featured artists from parentheses format if not already found
    if not featured_artists:
        feat_match = re.search(r"\((?:feat|ft)\.?\s*([^)]+)\)", title, re.IGNORECASE)
        if feat_match:
            feat_text = feat_match.group(1)

            # Split featured artists on commas, semicolons, and 'and'
            raw_artists = re.split(r"[,;]|\s+and\s+", feat_text, flags=re.IGNORECASE)
            featured_artists = []
            for artist in raw_artists:
                clean_artist = artist.strip()
                if clean_artist:
                    featured_artists.append(clean_artist)

    # Remove featuring info from title
    title = re.sub(r"\s*\((?:feat|ft)\.?[^)]+\)", "", title, flags=re.IGNORECASE)

    return title.strip(), featured_artists, main_artist


def process_link(link: str, cover_art: bool = False, music: bool = False):
    listdir_before = os.listdir()

    args = "--extract-audio "
    args += "--audio-format mp3 --audio-quality 256k"

    if cover_art:
        args += "--embed-thumbnail "

    os.system("youtube-dl" + " " + args + " " + link)

    listdir_after = os.listdir()
    newly_downloaded_file = None
    for file in listdir_after:
        if file not in listdir_before:
            newly_downloaded_file = file

    if newly_downloaded_file is None:
        raise Exception(f"Couldn't identify downloaded file for {link}")

    if music:
        metadata = get_yt_music_metadata(link)

        # Set metadata using our API
        set_song_title(newly_downloaded_file, metadata.title)
        set_artist(newly_downloaded_file, metadata.artists[0])
        set_album_artist(newly_downloaded_file, metadata.artists[0])
        set_album_title(newly_downloaded_file, metadata.album)
        if metadata.year is not None:
            set_year(newly_downloaded_file, metadata.year)

        # Search from back to front for "." indicating file extension
        # Front to back doesn't work if the title contains e.g. "producer ft. vocalist"
        dot_position = newly_downloaded_file.rfind(".")
        file_extension = newly_downloaded_file[dot_position:]
        final_filename = metadata.title + file_extension

        # If a file with the destination name already exists, delete it
        if os.path.exists(final_filename):
            os.remove(final_filename)

        # Rename file to title of song but keep extension
        os.rename(newly_downloaded_file, final_filename)

    print("---------------------------------------------------")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "target",
        help="YouTube link or path of a file containing a list of YouTube links",
    )
    parser.add_argument(
        "-c",
        "--cover-art",
        help="Embed video thumbnail as cover art",
        action="store_true",
    )
    parser.add_argument(
        "-m",
        "--music",
        help="Treat this as a YouTube music link (rather than e.g. a music video) and get the title, artist, and year.",
        action="store_true",
    )

    args = parser.parse_args()

    # Download songs to the temp folder
    os.chdir("./temp")

    # Check if the target is a URL or a file path
    is_http_url = args.target.startswith("http://")
    is_https_url = args.target.startswith("https://")
    is_www_url = args.target.startswith("www.")
    is_url = is_http_url or is_https_url or is_www_url

    if is_url:
        # URL
        process_link(args.target, args.cover_art, args.music)
    else:
        # Path to file containing list of links
        current_directory = os.getcwd()
        file_path = os.path.join(current_directory, args.target)
        with open(file_path, "r") as f:
            lines = f.readlines()

        for line in lines:
            print(f"Downloading {line}", end="")
            process_link(line, args.cover_art, args.music)

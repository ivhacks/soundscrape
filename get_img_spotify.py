import re

import requests


REQUEST_TIMEOUT = 20

# oembed is spotify's documented public embed api, its thumbnail is 300x300.
# i.scdn.co ids are ab67616d (album cover) + a size code: 00001e02 = 300,
# 000082c1 = original upload. undocumented, test_spotify_full_size guards it
_COVER_ID = re.compile(r"ab67616d[0-9a-f]{8}[0-9a-f]+")
_TRACK_ID = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z]+/)?(?:embed/)?track/([A-Za-z0-9]+)"
)


def _thumbnail_from_oembed(link: str) -> str | None:
    response = requests.get(
        "https://open.spotify.com/oembed", params={"url": link}, timeout=REQUEST_TIMEOUT
    )
    if not response.ok:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    thumbnail = payload.get("thumbnail_url")
    return thumbnail if isinstance(thumbnail, str) and thumbnail else None


def _thumbnail_from_embed(link: str) -> str | None:
    # spotify sometimes answers oembed without a thumbnail; the embed page still
    # lists the cover images
    match = _TRACK_ID.search(link)
    if not match:
        return None
    response = requests.get(
        f"https://open.spotify.com/embed/track/{match.group(1)}",
        timeout=REQUEST_TIMEOUT,
    )
    if not response.ok:
        return None
    ids = _COVER_ID.findall(response.text)
    for image_id in ids:
        if image_id.startswith("ab67616d00001e02"):
            return image_id
    return ids[0] if ids else None


def get_image_spotify(link: str) -> bytes:
    thumbnail = _thumbnail_from_oembed(link) or _thumbnail_from_embed(link)
    if not thumbnail:
        raise ValueError(f"No Spotify cover art found for {link}")

    image_id = thumbnail.split("/")[-1]
    if not image_id.startswith("ab67616d"):
        raise ValueError(f"Not a Spotify album cover: {image_id}")
    image_id = "ab67616d000082c1" + image_id[len("ab67616d00001e02") :]

    image_response = requests.get(
        f"https://i.scdn.co/image/{image_id}", timeout=REQUEST_TIMEOUT
    )
    image_response.raise_for_status()

    return image_response.content

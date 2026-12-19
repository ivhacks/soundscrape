import base64
from io import BytesIO

from PIL import Image
from pydantic import BaseModel

from ai_client import vision_parse


# long edge of the picture we send. the model still hears the real pixel size.
PREVIEW_MAX_EDGE = 768


class CoverArtPick(BaseModel):
    index: int
    acceptable: bool
    reason: str


class CoverArtChoice:
    index: int
    reason: str

    def __init__(self, index: int, reason: str):
        self.index = index
        self.reason = reason


class Candidate:
    index: int
    image_bytes: bytes
    width: int
    height: int

    def __init__(self, index: int, image_bytes: bytes, width: int, height: int):
        self.index = index
        self.image_bytes = image_bytes
        self.width = width
        self.height = height

    def pixels(self) -> int:
        return self.width * self.height


def _load_candidates(images: list[bytes]) -> list[Candidate]:
    candidates = []
    for index, image_bytes in enumerate(images):
        try:
            image = Image.open(BytesIO(image_bytes))
            image.load()
        except Exception:
            continue
        candidates.append(Candidate(index, image_bytes, image.width, image.height))
    return candidates


def _is_square(candidate: Candidate) -> bool:
    if candidate.height == 0:
        return False
    aspect = candidate.width / candidate.height
    if aspect < 0.9:
        return False
    if aspect > 1.1:
        return False
    return True


def _highest_resolution(candidates: list[Candidate]) -> Candidate:
    best = candidates[0]
    for candidate in candidates[1:]:
        if candidate.pixels() > best.pixels():
            best = candidate
        elif candidate.pixels() == best.pixels():
            if len(candidate.image_bytes) > len(best.image_bytes):
                best = candidate
    return best


def preview_for_vision(image_bytes: bytes) -> tuple[bytes, str]:
    image = Image.open(BytesIO(image_bytes))
    image.load()
    longest = image.width
    if image.height > longest:
        longest = image.height
    if longest <= PREVIEW_MAX_EDGE:
        mime = "png"
        if image.format == "JPEG":
            mime = "jpeg"
        elif image.format == "WEBP":
            mime = "webp"
        elif image.format == "GIF":
            mime = "gif"
        return image_bytes, mime

    image = image.convert("RGB")
    image.thumbnail((PREVIEW_MAX_EDGE, PREVIEW_MAX_EDGE))
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue(), "png"


def build_cover_prompt_parts(
    candidates: list[Candidate],
    artist: str = "",
    title: str = "",
    album: str = "",
    remix: bool = False,
) -> list:
    intro = (
        "These are candidate album covers. "
        "Pick the real cover with the highest resolution AND the highest visual quality. "
        "The numbers are the real file, width x height and file size in bytes. "
        "The picture may be a smaller preview of that file. "
        "A big pixel size with blur, blocky jpeg, or mushy edges is an upscale of a smaller image, "
        "and it is worse than a sharp smaller file. "
        "Heavy compression, watermarks, borders, and bad crops lose when a cleaner cover is in the list.\n"
    )
    if artist or title or album:
        intro += f"Track: {title}\nArtist: {artist}\nAlbum: {album}\n"
    if remix:
        intro += (
            "This track IS a remix. Prefer the remix-release cover "
            "(including covers labeled Remixes) over the original album cover.\n"
        )
    else:
        intro += (
            "This track is NOT a remix. Reject remix-edition covers "
            "(for example anything labeled REMIXES or clearly a remix compilation) "
            "when the original album cover is in the list.\n"
        )
    for candidate in candidates:
        intro += (
            f"Candidate {candidate.index}: {candidate.width}x{candidate.height}, "
            f"{len(candidate.image_bytes)} bytes\n"
        )

    parts = [{"type": "text", "text": intro}]
    for candidate in candidates:
        preview, mime = preview_for_vision(candidate.image_bytes)
        image_b64 = base64.b64encode(preview).decode("ascii")
        parts.append({"type": "text", "text": f"Candidate {candidate.index}:"})
        parts.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/{mime};base64,{image_b64}"},
            }
        )
    return parts


def choose_best_cover_art(
    images: list[bytes],
    artist: str = "",
    title: str = "",
    album: str = "",
    remix: bool = False,
) -> CoverArtChoice:
    candidates = _load_candidates(images)
    if not candidates:
        raise ValueError("no valid cover art candidates")

    square = []
    for candidate in candidates:
        if _is_square(candidate):
            square.append(candidate)
    if square:
        pool = square
    else:
        pool = candidates

    if len(pool) == 1:
        only = pool[0]
        return CoverArtChoice(only.index, "only usable candidate")

    try:
        pick = vision_parse(
            build_cover_prompt_parts(
                pool, artist=artist, title=title, album=album, remix=remix
            ),
            CoverArtPick,
        )
    except Exception:
        fallback = _highest_resolution(pool)
        return CoverArtChoice(fallback.index, "vision failed, used highest resolution")

    indexes = []
    for candidate in pool:
        indexes.append(candidate.index)
    if pick.index not in indexes:
        fallback = _highest_resolution(pool)
        return CoverArtChoice(
            fallback.index, "vision returned a bad index, used highest resolution"
        )

    if not pick.acceptable:
        fallback = _highest_resolution(pool)
        return CoverArtChoice(
            fallback.index, "no acceptable cover, used highest resolution"
        )

    return CoverArtChoice(pick.index, pick.reason)

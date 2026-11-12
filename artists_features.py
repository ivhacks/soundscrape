import os
import re

from openai import OpenAI
from pydantic import BaseModel
import yaml


def search_prompt(artist: str, song_title: str) -> str:
    return f"""
            Given: {artist} - {song_title}

            List the officially credited artists and features as they appear on streaming platforms/charts.

            RULES:
            - Artists = collaborators formally listed in the artist field (producers, co-writers, vocalists who are credited as artists)
            - Features = vocalists/guests marked with "feat." or "ft."
            - ONLY include names that are officially credited
            - DO NOT include: producers who aren't credited as artists, uncredited vocalists, real names of aliased artists
            - If the given artist string already lists multiple names, include EVERY one of those names
            - Keep names spelled as they appear in the given artist string, but use the artist's official capitalization/stylization from their streaming/store profile (stores and filenames often flatten it: "Isoxo" is "ISOxo", "Deadmau5" is "deadmau5")
            - Names marked feat./ft./featuring in the song title are Features, never Artists
            - Order artists by fame (most well-known first). Order features the same way.
            - If no features exist, write "(no features)"
            - Format: "Artists: X, Y. Features: Z" or "Artists: X, Y" (if no features)

            EXACT FORMAT:
            With features: "Artists: X, Y. Features: Z"
            Without features: "Artists: X, Y"

            EXAMPLES:
            ✓ Zedd - Clarity (feat. Foxes) → "Artists: Zedd. Features: Foxes"
            ✓ ISOKNOCK - PAIN → "Artists: ISOKNOCK, Knock2, ISOxo"
            ✓ Skrillex - Rumble → "Artists: Skrillex, Fred again.., Flowdan"
            ✓ Ninajirachi - Battery Death → "Artists: Ninajirachi"
            ✓ Juelz, Hex Cougar, Adam Fadi - options → "Artists: Juelz, Hex Cougar, Adam Fadi"

            WRONG - DO NOT DO THIS:
            ✗ Adding commentary: 'okay, i understand...' or 'i'll check...'
            ✗ Adding newlines or extra formatting
            ✗ Writing "(no features)"
            ✗ Including uncredited producers (Ginger Scott is NOT credited on Ninajirachi - Battery Death)
            ✗ Repeating the song title anywhere in the response

            YOUR ENTIRE RESPONSE MUST BE EXACTLY ONE LINE starting with 'Artists:'
            NO acknowledgment, NO explanation, NO extra text before or after.
            Do NOT write the song title in the response.

            CRITICAL: 
            - If there are no features, your response ends after listing the artists
            - Don't include a vocaloid in the feature list unless it's EXPLICITLY listed. Vocaloids are software used by the producer, they are not artists.
            - NEVER write the word "Features:" unless actual feature names follow it
            """


def artists_line_from_response(text: str) -> str:
    # web_search models love a chatty preamble; keep only the Artists: line
    match = re.search(r"Artists:\s*.+", text, re.IGNORECASE)
    if not match:
        raise ValueError(f"No Artists: line in response: {text}")
    return match.group(0).strip()


def structure_prompt(artist: str, song_title: str, first_response: str) -> str:
    return f"""The following is a response about the artists and features for the song {artist} - {song_title}:
            
            {first_response}
            
            Parse this into the expected format:
            - Extract all artist names into an "artists" list
            - Extract all feature names into a "features" list (empty list if no features)
            - Keep names spelled exactly as in the response (do not "correct" spelling)
            
            Return only the structured data, no explanation."""


class ArtistsAndFeaturesTemplate(BaseModel):
    artists: list[str]
    features: list[str]


class ArtistsAndFeatures:
    artists: list[str]
    features: list[str]

    def __init__(self, artists: list[str], features: list[str]):
        self.artists = artists
        self.features = features


def _get_grok_client() -> OpenAI:
    with open(os.environ.get("SOUNDSCRAPE_SECRETS_PATH", "secrets.yaml"), "r") as f:
        config = yaml.safe_load(f)
        xai_api_key = config["xai_api_key"]

    return OpenAI(api_key=xai_api_key, base_url="https://api.x.ai/v1", timeout=180)


def find_artists_and_features(artist: str, song_title: str) -> ArtistsAndFeatures:
    client = _get_grok_client()

    prompt = search_prompt(artist, song_title)

    response = client.responses.create(
        model="grok-4.5",
        input=prompt,
        tools=[{"type": "web_search"}],
    )
    response_text = response.output_text
    if not response_text:
        raise ValueError("No response from Grok API")
    response_text = artists_line_from_response(response_text)
    print(response_text)

    # retry structure parse only (cheap); never re-run web_search
    last_err: Exception | None = None
    for _ in range(3):
        try:
            prompt = structure_prompt(artist, song_title, response_text)

            completion = client.beta.chat.completions.parse(
                model="grok-3-mini",
                messages=[{"role": "user", "content": prompt}],
                response_format=ArtistsAndFeaturesTemplate,
            )

            parsed = completion.choices[0].message.parsed
            if not isinstance(parsed, ArtistsAndFeaturesTemplate):
                raise ValueError("Invalid response format from Grok API")
            if not parsed.artists:
                raise ValueError("empty artists list from structure parse")

            return ArtistsAndFeatures(parsed.artists, parsed.features)
        except ValueError as e:
            last_err = e

    assert last_err is not None
    raise last_err


def _is_stylized(name: str) -> bool:
    # "Isoxo"/"Rocket Rese" is just title case, "ISOxo"/"deadmau5" is deliberate
    return name != name.title()


def unify_artist_case(name_lists: list[list[str]]) -> list[list[str]]:
    """Use one spelling per case-insensitive name across all the lists, so one
    track can't say ISOxo while the rest say Isoxo. Stylized spellings win over
    plain title case (the AI only stylizes on purpose), then the most common."""
    variants: dict[str, dict[str, int]] = {}
    for names in name_lists:
        for name in names:
            counts = variants.setdefault(name.lower(), {})
            counts[name] = counts.get(name, 0) + 1

    canonical = {}
    for key, counts in variants.items():
        canonical[key] = max(counts, key=lambda n: (_is_stylized(n), counts[n]))

    return [[canonical[name.lower()] for name in names] for names in name_lists]

import re
from typing import List


_VERSION_PARENS = re.compile(
    r"\((?=[^()]*(?:\bfeat\b|\bft\b|\bwith\b|remix|\bmix\b|version|\bedit\b|\bvip\b|\bdub\b"
    r"|acoustic|extended|instrumental|remaster|explicit|\bclean\b|\bdirty\b|\blive\b|bootleg|rework|flip))[^()]*\)",
    re.IGNORECASE,
)


def clean_title(title):
    no_explicit = remove_explicit(title)

    # only strip parentheticals that are version/feature info, so real title parts like
    # "a.i.ngel (Become God)" or "Last Friday Night (T.G.I.F.)" survive
    no_parens = re.sub(_VERSION_PARENS, "", no_explicit)
    no_brackets = re.sub(r"\[.*\]", "", no_parens)
    no_ft = no_brackets.split("ft.")[0]
    no_feat = no_ft.split("feat.")[0]
    no_Feat = no_feat.split("Feat.")[0]
    # strip leading track numbers like "09. Lionhearted" or "9 - Sea Of Voices"
    no_track_num = re.sub(r"^\d+\s*[\.\-]\s*", "", no_Feat.strip())

    return no_track_num.strip()


def parse_version(title):
    # the "(... Remix) [Extended Mix]" parts that clean_title strips, same regexes
    no_explicit = remove_explicit(title)
    parens = re.findall(r"\(.*\)", no_explicit)
    brackets = re.findall(r"\[.*\]", re.sub(r"\(.*\)", "", no_explicit))
    return " ".join(parens + brackets)


def clean_artist(artist):
    no_semicolons = artist.replace(";", "")
    no_commas = no_semicolons.replace(",", "")
    return no_commas.strip()


def remove_explicit(input: str) -> str:
    no_parens = re.sub(r"\(explicit\)", "", input, flags=re.IGNORECASE).strip()
    no_brackets = re.sub(r"\[explicit\]", "", no_parens, flags=re.IGNORECASE).strip()
    no_explicit = re.sub(r"\bexplicit$", "", no_brackets, flags=re.IGNORECASE).strip()
    return no_explicit


def parse_features(input: str) -> List[str]:
    features = []

    # Pattern 1: (feat. Artist) or (Feat. Artist) or (ft. Artist) or (featuring Artist)
    paren_feature = re.search(
        r"\((feat\.|Feat\.|ft\.|featuring)\s+(.+?)\)", input, re.IGNORECASE
    )
    if paren_feature:
        features.append(paren_feature.group(2).strip())

    # Pattern 2: Title feat./ft./featuring Artist (same variants as parenthesized)
    non_paren_feature = re.search(
        r"\s(feat\.|Feat\.|ft\.|featuring)\s+(.+)$", input, re.IGNORECASE
    )
    if non_paren_feature and not paren_feature:
        features.append(non_paren_feature.group(2).strip())

    return features


def parse_remixers(input: str) -> List[str]:
    # "(Sumant & Asdek Remix)" -> ["Sumant", "Asdek"]
    remix = re.search(r"[\[(]([^\[\]()]+?)\s+remix[\])]", input, re.IGNORECASE)
    if not remix:
        return []
    return [r.strip() for r in re.split(r"\s*(?:&|,|\band\b)\s*", remix.group(1))]


def parse_mix(input: str) -> str:
    # "[Extended Mix]" or "(Radio Mix)" -> "Extended Mix" (title-cased), "" if none. \bmix skips "remix"
    mix = re.search(r"[\[(]([^\[\]()]*?\bmix)[\])]", input, re.IGNORECASE)
    if not mix or mix.group(1).strip().lower() == "original mix":
        # "Original Mix" just labels the plain version, so it stays out of titles and filenames
        return ""
    return mix.group(1).strip().title() if mix else ""


def format_title(title: str, remixers: List[str], mix: str, features: List[str]) -> str:
    # rebuild "title (X Remix) [Extended Mix] (feat. Y)" from the parsed fields
    if remixers:
        title += f" ({' & '.join(remixers)} Remix)"
    if mix:
        title += f" [{mix}]"
    if features:
        title += f" (feat. {', '.join(features)})"
    return title


def parse_artists(input: str) -> List[str]:
    # Artists with "and" in their names that shouldn't be split
    and_exceptions = ["Matisse and Sadko"]

    artists = []
    working_input = input
    placeholders = {}

    # Replace exceptions with placeholders to protect them from splitting
    for i, exception in enumerate(and_exceptions):
        placeholder = f"__ARTIST_PLACEHOLDER_{i}__"
        # Check both "and" and "&" variants of the exception
        and_variant = exception
        ampersand_variant = exception.replace(" and ", " & ")

        # Replace both variants if found (case insensitive)
        for variant in [and_variant, ampersand_variant]:
            pattern = re.escape(variant)
            if re.search(pattern, working_input, re.IGNORECASE):
                working_input = re.sub(
                    pattern, placeholder, working_input, flags=re.IGNORECASE
                )
                placeholders[placeholder] = variant
                break

    # Split on comma, semicolon, ampersand, or " and "
    artist_parts = re.split(r"[,;&]|\s+and\s+", working_input, flags=re.IGNORECASE)

    for artist in artist_parts:
        clean_artist = artist.strip()
        if clean_artist:  # Only add non-empty strings
            # Restore any placeholders
            for placeholder, original in placeholders.items():
                if placeholder in clean_artist:
                    clean_artist = clean_artist.replace(placeholder, original)
            artists.append(clean_artist)

    return artists

from unittest import TestCase

import pytest

from parse_and_clean import (
    clean_artist,
    clean_title,
    format_title,
    parse_artists,
    parse_features,
    parse_mix,
    parse_remixers,
    remove_explicit,
)


@pytest.mark.xdist_group(name="parse_clean")
class CleanTitleTests(TestCase):
    def test_clean_title_parens(self):
        input_title = "Downfall (feat. Lexi Norton)"
        expected_output = "Downfall"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_ft(self):
        input_title = "Clarity ft. Foxes"
        expected_output = "Clarity"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_feat(self):
        input_title = "Emotional feat. Matthew Koma"
        expected_output = "Emotional"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_capital_feat(self):
        input_title = "Song Title Feat. Another Artist"
        expected_output = "Song Title"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_brackets(self):
        input_title = "Song Title [Remix]"
        expected_output = "Song Title"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_mixed(self):
        input_title = "Talk About It Feat. Desirée Dawson [Virtual Riot Remix]"
        expected_output = "Talk About It"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_no_features(self):
        input_title = "Simple Song Title"
        expected_output = "Simple Song Title"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_whitespace(self):
        input_title = "  Song Title  "
        expected_output = "Song Title"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_explicit_removal(self):
        input_title = "Downfall (feat. Lexi Norton)"
        expected_output = "Downfall"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_push(self):
        input_title = "Push (feat. OFFAIAH)"
        expected_output = "Push"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_track_number_dot(self):
        input_title = "09. Lionhearted"
        expected_output = "Lionhearted"
        self.assertEqual(clean_title(input_title), expected_output)

    def test_clean_title_track_number_dash(self):
        input_title = "10 - Sea Of Voices"
        expected_output = "Sea Of Voices"
        self.assertEqual(clean_title(input_title), expected_output)


@pytest.mark.xdist_group(name="parse_clean")
class CleanArtistTests(TestCase):
    def test_clean_artist_semicolons_and_commas(self):
        input_artist = "Virual Riot; Submatik, Holly Drummond"
        expected_output = "Virual Riot Submatik Holly Drummond"
        self.assertEqual(clean_artist(input_artist), expected_output)

    def test_clean_artist_semicolons_only(self):
        input_artist = "Artist One; Artist Two"
        expected_output = "Artist One Artist Two"
        self.assertEqual(clean_artist(input_artist), expected_output)

    def test_clean_artist_commas_only(self):
        input_artist = "Artist One, Artist Two"
        expected_output = "Artist One Artist Two"
        self.assertEqual(clean_artist(input_artist), expected_output)

    def test_clean_artist_no_separators(self):
        input_artist = "Single Artist"
        expected_output = "Single Artist"
        self.assertEqual(clean_artist(input_artist), expected_output)

    def test_clean_artist_whitespace(self):
        input_artist = "  Artist Name  "
        expected_output = "Artist Name"
        self.assertEqual(clean_artist(input_artist), expected_output)


@pytest.mark.xdist_group(name="parse_clean")
class RemoveExplicitTests(TestCase):
    def test_parens(self):
        input_title = "Downfall (explicit)"
        expected_output = "Downfall"
        self.assertEqual(remove_explicit(input_title), expected_output)

    def test_brackets(self):
        input_title = "Song Title [explicit]"
        expected_output = "Song Title"
        self.assertEqual(remove_explicit(input_title), expected_output)

    def test_explicit_end(self):
        input_title = "Song Title explicit"
        expected_output = "Song Title"
        self.assertEqual(remove_explicit(input_title), expected_output)

    def test_no_explicit(self):
        input_title = "Song Title"
        expected_output = "Song Title"
        self.assertEqual(remove_explicit(input_title), expected_output)

    def test_legit_explicit(self):
        input_title = "hongdae guy explicit thoughts"
        expected_output = "hongdae guy explicit thoughts"
        self.assertEqual(remove_explicit(input_title), expected_output)


@pytest.mark.xdist_group(name="parse_clean")
class FindFeaturesTests(TestCase):
    def test_parens(self):
        input_title = "Downfall (feat. Lexi Norton)"
        expected_output = ["Lexi Norton"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_parens_capital_feat(self):
        input_title = "Bass Drop Madness (Feat. DJ Sleepless)"
        expected_output = ["DJ Sleepless"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_parens_ft(self):
        input_title = "Bangarang (ft. Sirah)"
        expected_output = ["Sirah"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_parens_featuring(self):
        input_title = "twelfth dimension (featuring 3 White Monsters)"
        expected_output = ["3 White Monsters"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_no_parens_feat(self):
        input_title = "Wake Me Up feat. Aloe Blacc"
        expected_output = ["Aloe Blacc"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_no_parens_capital_feat(self):
        input_title = "Stay Feat. Alessia Cara"
        expected_output = ["Alessia Cara"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_no_parens_ft(self):
        input_title = "Titanium ft. Sia"
        expected_output = ["Sia"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_no_parens_featuring(self):
        input_title = "Scared to be Lonely featuring Dua Lipa"
        expected_output = ["Dua Lipa"]
        self.assertEqual(parse_features(input_title), expected_output)

    def test_no_features_found(self):
        input_title = "Solo Bangers Only"
        expected_output = []
        self.assertEqual(parse_features(input_title), expected_output)


@pytest.mark.xdist_group(name="parse_clean")
class ParseArtistsTests(TestCase):
    def test_ampersand(self):
        input = "Essgener & knock tuah"
        expected_output = ["Essgener", "knock tuah"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_comma(self):
        input = "jousboxx, jousbocc"
        expected_output = ["jousboxx", "jousbocc"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_semicolon(self):
        input = "Virtual Riot; Skrillex"
        expected_output = ["Virtual Riot", "Skrillex"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_and(self):
        input = "Martin Garrix and Zedd"
        expected_output = ["Martin Garrix", "Zedd"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_and_with_exception_ampersand(self):
        input = "Martin Garrix and Matisse & Sadko"
        expected_output = ["Martin Garrix", "Matisse & Sadko"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_and_with_exception_and(self):
        input = "Martin Garrix and Matisse and Sadko"
        expected_output = ["Martin Garrix", "Matisse and Sadko"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_ampersand_with_exception_ampersand(self):
        input = "Martin Garrix & Matisse & Sadko"
        expected_output = ["Martin Garrix", "Matisse & Sadko"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_ampersand_with_exception_and(self):
        input = "Martin Garrix & Matisse and Sadko"
        expected_output = ["Martin Garrix", "Matisse and Sadko"]
        self.assertEqual(parse_artists(input), expected_output)

    def test_exception_solo(self):
        input = "Matisse and Sadko"
        expected_output = ["Matisse and Sadko"]
        self.assertEqual(parse_artists(input), expected_output)


@pytest.mark.xdist_group(name="parse_clean")
class ParseRemixTests(TestCase):
    def test_remix_and_extended(self):
        input_title = "alive (sumant & asdek remix) [EXTENDED MIX]"
        self.assertEqual(parse_remixers(input_title), ["sumant", "asdek"])
        self.assertEqual(parse_mix(input_title), "Extended Mix")

    def test_capital_remix(self):
        input_title = "Ghosts (Sumant Remix)"
        self.assertEqual(parse_remixers(input_title), ["Sumant"])
        self.assertEqual(parse_mix(input_title), "")

    def test_lowercase_extended(self):
        input_title = "five hours [extended mix]"
        self.assertEqual(parse_remixers(input_title), [])
        self.assertEqual(parse_mix(input_title), "Extended Mix")

    def test_mixed_brackets(self):
        input_title = "Alone [Marshmello Remix] (Extended Mix)"
        self.assertEqual(parse_remixers(input_title), ["Marshmello"])
        self.assertEqual(parse_mix(input_title), "Extended Mix")

    def test_remix_with_feature(self):
        input_title = "Clarity (Tiesto Remix) (feat. Foxes)"
        self.assertEqual(parse_remixers(input_title), ["Tiesto"])
        self.assertEqual(parse_features(input_title), ["Foxes"])

    def test_original_mix_dropped(self):
        self.assertEqual(parse_mix("Nightcall (Original Mix)"), "")
        self.assertEqual(parse_mix("Nightcall [original mix]"), "")
        self.assertEqual(parse_mix("Nightcall [Extended Mix]"), "Extended Mix")
        self.assertEqual(parse_mix("Nightcall (Club Mix)"), "Club Mix")

    def test_no_remix(self):
        input_title = "Downfall (feat. Lexi Norton)"
        self.assertEqual(parse_remixers(input_title), [])
        self.assertEqual(parse_mix(input_title), "")


@pytest.mark.xdist_group(name="parse_clean")
class FormatTitleTests(TestCase):
    def test_remix_and_extended(self):
        self.assertEqual(
            format_title("five hours", ["sumant"], "Extended Mix", []),
            "five hours (sumant Remix) [Extended Mix]",
        )

    def test_remix_only(self):
        self.assertEqual(
            format_title("Ghosts", ["Sumant", "Asdek"], "", []),
            "Ghosts (Sumant & Asdek Remix)",
        )

    def test_extended_only(self):
        self.assertEqual(
            format_title("five hours", [], "Extended Mix", []),
            "five hours [Extended Mix]",
        )

    def test_remix_extended_feature(self):
        self.assertEqual(
            format_title("somebody to love", ["sumant"], "Extended Mix", ["Usher"]),
            "somebody to love (sumant Remix) [Extended Mix] (feat. Usher)",
        )

    def test_nothing(self):
        self.assertEqual(format_title("Downfall", [], "", []), "Downfall")


def test_clean_title_strips_dirty_tag():
    from parse_and_clean import clean_title

    assert clean_title("fw me (dirty) Explicit") == "fw me"
    assert clean_title("fw me (Dirty)") == "fw me"
    # a mix label that mentions dirty is still parsed as a mix
    assert clean_title("Song (Dirty Mix)") == "Song"
    assert parse_mix("Song (Dirty Mix)") == "Dirty Mix"


def test_clean_title_keeps_non_version_parens():
    from parse_and_clean import clean_title

    assert clean_title("a.i.ngel (Become God) (Original Mix)") == "a.i.ngel (Become God)"
    assert clean_title("Last Friday Night (T.G.I.F.) (Original Mix)") == "Last Friday Night (T.G.I.F.)"
    assert clean_title("Sacrifice (feat. Sam Harper) (Emrys Extended Remix)") == "Sacrifice"

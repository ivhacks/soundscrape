import os
import re  # regex
import sys

from bs4 import BeautifulSoup, Comment
from fuzzywuzzy import fuzz  # Fuzzy string matching library
import requests
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.wait import WebDriverWait

from parse_and_clean import clean_artist, clean_title
from stealth_driver import USER_AGENT, create_stealth_driver


# Genius hashes the styled-components suffix; match the stable prefix only.
LYRICS_CONTAINER_CLASS_PREFIX = "Lyrics__Container"
LYRICS_CONTAINER_CSS = f"[class*='{LYRICS_CONTAINER_CLASS_PREFIX}']"


def is_lyrics_container_class(class_attr):
    if not class_attr:
        return False
    if isinstance(class_attr, str):
        classes = class_attr.split()
    else:
        classes = class_attr
    for class_name in classes:
        if class_name.startswith(LYRICS_CONTAINER_CLASS_PREFIX):
            return True
    return False


# Take in a URL and return a beautifulSoup object of the page
def soup_url(url):
    response = requests.get(url)
    html = response.text
    return BeautifulSoup(str(html), "html.parser")


def match_confidence(real_title, real_artist, test_title, test_artist):
    title_ratio = fuzz.ratio(real_title, test_title)
    artist_ratio = fuzz.ratio(real_artist, test_artist)

    # Exclude results that are very certainly wrong
    if title_ratio < 50:
        title_ratio = 0

    if artist_ratio < 50:
        artist_ratio = 0

    return artist_ratio + title_ratio


def search_term_preprocessing(input_string):
    return input_string.replace("&", "%26")


GENIUS_HTTP_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "en-US,en;q=0.9",
}


def genius_search_song_url(artist, title):
    """Pick the best Genius song result for artist/title from Genius's search JSON."""
    response = requests.get(
        "https://genius.com/api/search/multi",
        params={"q": f"{artist} {title}"},
        headers=GENIUS_HTTP_HEADERS,
        timeout=20,
    )
    response.raise_for_status()
    sections = response.json()["response"]["sections"]

    found_result = False
    best_confidence = 0
    best_url = None
    seen = set()
    for section in sections:
        if section.get("type") not in ("top_hit", "song"):
            continue
        for hit in section.get("hits", []):
            if hit.get("type") != "song":
                continue
            result = hit["result"]
            url = result["url"]
            if url in seen:
                continue
            seen.add(url)
            found_result = True
            a_title = result["title"].strip().lower()
            a_artist = result["artist_names"].strip().lower()
            confidence = match_confidence(title, artist, a_title, a_artist)
            if confidence > best_confidence:
                best_url = url
                best_confidence = confidence

    if not found_result or best_confidence == 0:
        return None
    return best_url


def get_html_genius_http(artist, title):
    best_url = genius_search_song_url(artist, title)
    if best_url is None:
        return None
    response = requests.get(best_url, headers=GENIUS_HTTP_HEADERS, timeout=20)
    response.raise_for_status()
    html = response.text
    soup = BeautifulSoup(html, "html.parser")
    if soup.title is not None and "just a moment" in soup.title.get_text().lower():
        raise ValueError(f"Genius served a Cloudflare challenge for {best_url}")
    # instrumental pages have no lyrics container, which extracts to ""
    if not soup.find_all(class_=is_lyrics_container_class) and not soup.find(
        string=re.compile("instrumental", re.IGNORECASE)
    ):
        raise ValueError(f"No lyrics container on Genius page {best_url}")
    # keep the original markup (no prettify) so spacing inside words is preserved
    return html


def get_html_genius(artist, title, cache=False):
    # Make input case insensitive
    artist = artist.lower()
    title = title.lower()

    cache_path = os.path.join(os.getcwd(), "cached_html")
    cache_filename = (
        re.sub(" ", "_", artist) + "_" + re.sub(" ", "_", title) + "_genius.html"
    )
    cache_full_path = os.path.join(cache_path, cache_filename)

    if cache:
        # Does cache dir exist?
        if os.path.isdir(cache_path):
            # Is the HTML for this particular song cached?
            if os.path.isfile(cache_full_path):
                with open(cache_full_path, "r", encoding="utf-8") as f:
                    html = f.read()

                print(f"Found HTML for {artist} - {title} in cache!")
                return html
        else:
            os.mkdir(cache_path)

    try:
        lyrics_page_html = get_html_genius_http(artist, title)
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"Genius plain HTTP lookup failed ({e}); falling back to Selenium")
        lyrics_page_html = get_html_genius_selenium(artist, title)

    if cache and lyrics_page_html is not None:
        with open(cache_full_path, "w", encoding="utf-8") as f:
            f.write(lyrics_page_html)

    return lyrics_page_html


def get_html_genius_selenium(artist, title, cache=False):
    # Make input case insensitive
    artist = artist.lower()
    title = title.lower()

    cache_path = os.path.join(os.getcwd(), "cached_html")
    cache_filename = (
        re.sub(" ", "_", artist) + "_" + re.sub(" ", "_", title) + "_genius.html"
    )
    cache_full_path = os.path.join(cache_path, cache_filename)

    if cache:
        # Does cache dir exist?
        if os.path.isdir(cache_path):
            # Is the HTML for this particular song cached?
            if os.path.isfile(cache_full_path):
                with open(cache_full_path, "r", encoding="utf-8") as f:
                    html = f.read()

                print(f"Found HTML for {artist} - {title} in cache!")
                return html
        else:
            os.mkdir(cache_path)

    processed_artist = search_term_preprocessing(artist)
    processed_title = search_term_preprocessing(title)

    last_err: Exception | None = None
    lyrics_page_html = None

    # one retry: chrome thrash under parallel tests can drop a navigation
    for _ in range(2):
        driver = create_stealth_driver()
        try:
            driver.get(
                f"https://genius.com/search?q={processed_artist}+{processed_title}"
            )

            wait_for_section = WebDriverWait(driver, 60)
            wait_for_section.until(
                expected_conditions.presence_of_element_located(
                    (By.TAG_NAME, "search-result-section")
                )
            )
            result_sections = driver.find_elements(By.TAG_NAME, "search-result-section")

            wait_for_label = WebDriverWait(driver, 60)
            wait_for_label.until(
                expected_conditions.presence_of_element_located(
                    (By.CLASS_NAME, "search_results_label")
                )
            )
            song_results_section_html = None
            for item in result_sections:
                try:
                    result_label = item.find_element(
                        By.CLASS_NAME, "search_results_label"
                    )
                    if result_label.get_attribute("innerHTML") == "Songs":
                        song_results_section_html = item.get_attribute("innerHTML")
                        break
                except WebDriverException:
                    # This page is weird and not all the results sections have this label
                    continue

            if song_results_section_html is None:
                raise ValueError("Could not find Songs section on Genius search page")

            search_soup = BeautifulSoup(song_results_section_html, "html.parser")

            anchors = search_soup.find_all(class_="mini_card")

            found_result = False
            best_confidence = 0
            best_url = None

            for anchor in anchors:
                a_title = (
                    anchor.find_all(class_="mini_card-title")[0].text.strip().lower()
                )
                a_artist = (
                    anchor.find_all(class_="mini_card-subtitle")[0].text.strip().lower()
                )

                confidence = match_confidence(title, artist, a_title, a_artist)
                if confidence > best_confidence:
                    best_url = anchor["href"]
                    best_confidence = confidence

                found_result = True

            if not found_result:
                return None

            if best_confidence == 0 or best_url is None:
                return None

            driver.get(best_url)

            wait_for_lyrics_container = WebDriverWait(driver, 60)
            wait_for_lyrics_container.until(
                expected_conditions.presence_of_element_located(
                    (By.CSS_SELECTOR, LYRICS_CONTAINER_CSS)
                )
            )
            lyrics_page_soup = BeautifulSoup(str(driver.page_source), "html.parser")
            lyrics_page_html = str(lyrics_page_soup.prettify())
            last_err = None
            break
        except (TimeoutException, ValueError) as e:
            last_err = e
        finally:
            driver.quit()

    if last_err is not None:
        raise last_err
    if lyrics_page_html is None:
        raise ValueError("Genius lyrics page not loaded")

    if cache:
        with open(cache_full_path, "w", encoding="utf-8") as f:
            f.write(lyrics_page_html)

    return lyrics_page_html


def remove_newlines(input_string):
    # Remove extra backslashes preceding newlines
    no_leading_slashes_newlines = re.sub(
        "\\\\+\n", "\n", re.sub("\\\\+n", "\n", str(input_string))
    )

    # Remove newlines
    return re.sub("\n", "", no_leading_slashes_newlines)


def genius_parse_preprocessing(input_string: str):
    no_newlines = remove_newlines(input_string)

    # Remove square bracket sections (e.g. [Verse 1: Mitchel Cave]) by converting to string, applying regex substitution, then converting back to soup
    # https://stackoverflow.com/a/14599280
    return re.sub(r"[\[].*?[\]]", "", str(no_newlines))


def extract_lyrics_from_html_genius(html):
    lyrics_soup = BeautifulSoup(str(html), "html.parser")
    lyrics_divs = lyrics_soup.find_all(class_=is_lyrics_container_class)

    lyrics_divs_preprocessed_str = ""

    for div in lyrics_divs:
        lyrics_divs_preprocessed_str += genius_parse_preprocessing(div)

    soup_list = BeautifulSoup(lyrics_divs_preprocessed_str, "html.parser").contents

    all_lyrics = ""

    # Loop through each top-level lyrics div (usually one or a few)
    for soup in soup_list:
        all_lyrics += genius_parser(soup)

    all_lyrics = all_lyrics.strip()
    # Cap blank lines at one (br counting is per-container; joining divs can stack more)
    all_lyrics = re.sub(r"\n{3,}", "\n\n", all_lyrics)
    return all_lyrics


def separated_by_whitespace(item, raw_item):
    # Text right after an annotation/italic was stripped, so a separating space is re-added only
    # when the source had whitespace there: at the start of this text, or trailing inside the
    # previous element. Genius sometimes ends an annotation mid-word ("bro" + "ke"), with none.
    if raw_item[:1].isspace():
        return True
    prev = item.previous_sibling
    while prev is not None:
        if isinstance(prev, Comment):
            prev = prev.previous_sibling
            continue
        if prev.name is None:
            return str(prev)[-1:].isspace()
        if prev.name == "br":
            return False
        text = prev.get_text()
        if text.strip() or prev.name in ("a", "i", "em", "b"):
            return text[-1:].isspace()
        # empty span/div (ad placeholders); keep looking back
        prev = prev.previous_sibling
    return False


def insert_space_if_inline(lyrics):
    if len(lyrics) > 1 and lyrics[-1] != "\n":
        # This is an inline annotation, throw in a whitespace to compensate for the stripping
        return lyrics + " "

    return lyrics


def genius_parser(input_soup):
    contents = input_soup.contents
    lyrics = ""  # This will be stripped out anyway and it makes more consistent functionality for divs that don't begin with <br>
    num_consecutive_breaks = 0
    in_parens = False

    for i, item in enumerate(contents):
        if item.name == "a":
            # This is an annotated section, comprised of a span wrapped in an anchor tag
            # Get inside the anchor, find and recurse into the span (there might be \n, <br>, or other junk to skip)
            processed = None
            for sub_item in item.contents:
                if sub_item.name == "span":
                    processed = genius_parser(sub_item)
                    break

            if processed is None or len(processed.strip()) == 0:
                # If this is a dud, skip resetting break counter
                continue

            lyrics = insert_space_if_inline(lyrics)
            lyrics += processed

        elif item.name == "i" or item.name == "em":
            processed = genius_parser(item)
            if in_parens:
                # insert_space_if_inline(lyrics)
                lyrics += f"{processed.strip()}"
            else:
                lyrics = insert_space_if_inline(lyrics)
                lyrics += f"({processed.strip()})"

        elif item.name == "b":
            processed = genius_parser(item)

            lyrics = insert_space_if_inline(lyrics)
            lyrics += f"{processed.strip()}"

        elif item.name == "br":
            if num_consecutive_breaks < 2:
                lyrics += "\n"
                num_consecutive_breaks += 1
            continue

        elif (
            item.name == "span" or item.name == "div"
        ):  # Probably an ad or something else we don't care about
            continue

        else:
            raw_item = str(item)
            stripped_item = raw_item.strip()
            if len(stripped_item) > 0:
                # Implicitly trusting Genius not to go more than one parens deep to avoid having to do full-blown tokenization or whatever
                if in_parens:
                    if ")" in stripped_item and "(" not in stripped_item:
                        in_parens = False
                else:
                    if "(" in stripped_item and ")" not in stripped_item:
                        in_parens = True

                # If we're adding on to an existing line (e.g. because of an inline annotation followed by non-annotated lyrics), insert whitespace to compensate for stripping
                # Only when this text actually started with whitespace: Genius sometimes ends an annotation mid-word ("bro" + "ke").
                if (
                    len(lyrics) > 1
                    and lyrics[-1] != "\n"
                    and separated_by_whitespace(item, raw_item)
                ):
                    lyrics += " "
                    pass

                lyrics += stripped_item
            else:
                continue

        num_consecutive_breaks = 0

    # Post-processing

    # Sometimes italicized sections are wrapped in parens. Since we parenthesize all italics, that could result in double parens. Remove those.
    lyrics = lyrics.replace("((", "(")
    lyrics = lyrics.replace("))", ")")

    # Adding spaces after annotations could result in a space between text and a punctuation mark.
    # Since there's no legitimate reason for a space there, we can just fix it with a substitution.
    punctuations = [",", ".", "!", "?", ":", ";", "/", "\\", "%", "}", ")"]
    for punctuation in punctuations:
        lyrics = lyrics.replace(f" {punctuation}", punctuation)

    lyrics = lyrics.replace(
        "{ ", "{"
    )  # super edge case this will probably never happen

    lyrics = lyrics.replace(" ", " ")

    lyrics = lyrics.replace("’", "'")
    lyrics = lyrics.replace("‘", "'")
    lyrics = lyrics.replace("“", '"')
    lyrics = lyrics.replace("”", '"')

    lyrics = lyrics.replace("I'mma", "Imma")
    lyrics = lyrics.replace("i'mma", "imma")

    lyrics = lyrics.replace("I'ma", "Imma")
    lyrics = lyrics.replace("i'ma", "imma")

    lyrics = lyrics.replace("'Cause", "Cause")
    lyrics = lyrics.replace("'cause", "cause")

    lyrics = lyrics.replace("'Tryna", "Tryna")
    lyrics = lyrics.replace("'tryna", "tryna")

    lyrics = lyrics.replace("gon'", "gon")
    lyrics = lyrics.replace("Gon'", "Gon")

    lyrics = lyrics.replace("ya'", "ya")
    lyrics = lyrics.replace("Ya'", "Ya")

    lyrics = lyrics.replace("n' ", "ng ")
    lyrics = lyrics.replace("N' ", "NG ")
    lyrics = lyrics.replace("n'\n", "ng\n")
    lyrics = lyrics.replace("N'\n", "NG\n")
    lyrics = lyrics.replace("n')", "ng)")
    lyrics = lyrics.replace("N')", "NG)")

    return lyrics


def get_lyrics_genius(artist, title, cache=False):
    html = get_html_genius(artist, title, cache)
    if html is None:
        raise ValueError(f"No Genius match for {artist} - {title}")
    # empty string = instrumental / no lyrics on the page
    return extract_lyrics_from_html_genius(html)


def get_lyrics_azlyrics(artist, title):
    search_soup = soup_url(f"https://search.azlyrics.com/search.php?q={artist}+{title}")

    # Find bold tags
    bolds = search_soup.find_all("b")

    song_results_pane = None
    for bold in bolds:
        # Song results pane is labelled by a b tag with this text
        if bold.text == "Song results:":
            parent = bold.parent
            if parent is not None:
                song_results_pane = parent.parent
            break

    if song_results_pane is None:
        # Couldn't find this song
        return None

    # Find anchor tags
    anchors = song_results_pane.find_all("a")

    found_result = False
    best_confidence = 0
    best_url = None

    for anchor in anchors:
        # Valid links to lyrics pages have format like '1. "Breathe" - Mako'. All other a tags don't have periods.
        if "." in anchor.text:
            # just be happy it's not regex
            a_title = anchor.text[4 : anchor.text[4:].find('"') + 4].strip().lower()
            a_artist = anchor.text[anchor.text[1:].find("-") + 3 :].strip().lower()

            confidence = match_confidence(title, artist, a_title, a_artist)
            if confidence > best_confidence:
                best_url = anchor["href"]
                best_confidence = confidence

            # We found at least one result
            found_result = True

    if not found_result:
        return None

    if best_confidence == 0 or best_url is None:
        # None of the results were even close
        return None

    print(best_url)

    # Get lyrics page from link that best matched input title and artist
    lyrics_soup = soup_url(best_url)

    # The lyrics section is a div.
    divs = lyrics_soup.find_all("div")

    # The div containing the lyric starts with this comment
    licensing_comment_text = " Usage of azlyrics.com content by any third-party lyrics provider is prohibited by our licensing agreement. Sorry about that. "

    for i, div in enumerate(divs):
        # Get all comments in this div
        comments = div.find_all(string=lambda text: isinstance(text, Comment))

        # If the div has a comment, it might be our target div
        if len(comments) > 0:
            # Check if the first comment is the licensing warning
            if comments[0] == licensing_comment_text:
                divs_in_lyric_div_candidate = div.find_all("div")

                # The lyrics div has no divs nested inside it
                if len(divs_in_lyric_div_candidate) == 0:
                    # If we've passed all these tests, we definetly have the lyrics
                    return div.text.strip()

    return ""


def gen_filename_helper(input_string):
    illegal_chars = ['"', "*", "/", ":", "<", ">", "?", "\\", "|"]
    processed_string = input_string.strip()

    for char in illegal_chars:
        processed_string = processed_string.replace(char, "")

    return processed_string.replace(" ", "_").lower()


def generate_lyrics_filename(artist, title):
    cleaned_artist = gen_filename_helper(artist)
    cleaned_title = gen_filename_helper(title)

    filename = f"{cleaned_artist}_{cleaned_title}.txt"

    return filename


def notepad(artist, title, lyrics):
    lyric_filename = generate_lyrics_filename(artist, title)
    lyric_file_path = os.path.join(os.path.join(os.getcwd(), "temp"), lyric_filename)

    with open(lyric_file_path, "w", encoding="utf8") as f:
        f.write(lyrics)

    # move along hackers, nothing to see here
    os.system(f'notepad "{lyric_file_path}"')

    with open(lyric_file_path, "r", encoding="utf8") as f:
        edited_lyrics = f.read()

    os.remove(lyric_file_path)

    return edited_lyrics


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Please specify artist artist and title.")
        print('E.g: python3 lyric_getter.py "Jousboxx, Fyrebreak, Joelle J" "Beyond"')
        exit()

    artist = clean_artist(sys.argv[1])
    title = clean_title(sys.argv[2])

    # Since this script is being run standalone rather than having its functions called by lyric_adder,
    # We're most likely debugging. Cache HTML files so we don't have to keep redownloading them
    # If we're debugging parsing.
    print(get_lyrics_genius(artist, title, cache=False))

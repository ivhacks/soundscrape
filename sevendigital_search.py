import base64
import io
import os
import re
import time
from typing import Dict, List
from urllib.parse import quote_plus

from bs4 import BeautifulSoup
from openai import OpenAI
from PIL import Image, ImageDraw
from selenium.common.exceptions import (
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
import yaml

from stealth_driver import create_stealth_driver


def _grok_client() -> OpenAI:
    with open(os.environ.get("SOUNDSCRAPE_SECRETS_PATH", "secrets.yaml"), "r") as f:
        key = yaml.safe_load(f)["xai_api_key"]
    return OpenAI(api_key=key, base_url="https://api.x.ai/v1", timeout=180)


def _read_captcha_text(image_b64: str, mime: str = "jpeg") -> str:
    client = _grok_client()
    response = client.responses.create(
        model="grok-4.5",
        input=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_image",
                        "image_url": f"data:image/{mime};base64,{image_b64}",
                    },
                    {
                        "type": "input_text",
                        "text": "read captcha. reply ONLY the chars. no spaces no quotes.",
                    },
                ],
            }
        ],
    )
    text = (response.output_text or "").strip()
    # model sometimes adds junk; keep alnum only
    text = re.sub(r"[^A-Za-z0-9]", "", text)
    if not text:
        raise ValueError("empty captcha solution from vision")
    return text


def _solve_grid_captcha_vision(canvas_b64: str, instruction: str) -> List[int]:
    """Label a 3x3 captcha grid 1-9 and ask vision which tiles match instruction."""
    img = Image.open(io.BytesIO(base64.b64decode(canvas_b64))).convert("RGB")
    w, h = img.size
    cell_w, cell_h = w / 3, h / 3
    draw = ImageDraw.Draw(img)
    for idx in range(9):
        row, col = divmod(idx, 3)
        x0, y0 = int(col * cell_w), int(row * cell_h)
        draw.rectangle([x0 + 2, y0 + 2, x0 + 20, y0 + 20], fill=(0, 0, 0))
        draw.text((x0 + 7, y0 + 5), str(idx + 1), fill=(255, 255, 0))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    labeled_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    client = _grok_client()
    response = client.responses.create(
        model="grok-4.5",
        input=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_image",
                        "image_url": f"data:image/png;base64,{labeled_b64}",
                    },
                    {
                        "type": "input_text",
                        "text": (
                            "This is a 3x3 captcha grid with tiles numbered 1 to 9 "
                            "(yellow number in the top-left of each tile). "
                            f"Instruction: {instruction!r}. "
                            "Reply ONLY with the comma-separated tile numbers (1-9) "
                            "that match the instruction. No other text."
                        ),
                    },
                ],
            }
        ],
    )
    raw = (response.output_text or "").strip()
    return sorted({int(n) for n in re.findall(r"[1-9]", raw)})


def _is_aws_waf_challenge(driver) -> bool:
    """Return True if the current page is an AWS WAF challenge/captcha page."""
    try:
        title = driver.title or ""
        src = driver.page_source or ""
    except WebDriverException:
        return False
    return (
        "Let's confirm you are human" in title
        or "awsWafCookieDomainList" in src
        or "captcha.awswaf.com" in src
        or "amzn-captcha-root" in src
    )


def _click_element(driver, element) -> None:
    try:
        element.click()
    except (ElementNotInteractableException, WebDriverException):
        driver.execute_script("arguments[0].click();", element)


def _confirm_ready(driver) -> bool:
    """True if the grid's Confirm button is visible (not the 'Loading' state)."""
    try:
        return any(
            b.is_displayed()
            for b in driver.find_elements(By.ID, "amzn-btn-verify-internal")
        )
    except WebDriverException:
        return False


def solve_aws_waf_captcha(driver, _allow_reload: bool = True) -> None:
    """Solve AWS WAF 'Let's confirm you are human' 3x3 grid captcha via vision."""
    # First wait briefly for either the silent JS challenge to clear or the
    # Begin button / puzzle grid to render.
    try:
        WebDriverWait(driver, 15).until(
            lambda d: not _is_aws_waf_challenge(d)
            or bool(d.find_elements(By.ID, "amzn-captcha-verify-button"))
            or bool(d.find_elements(By.ID, "amzn-grid-instructions"))
        )
    except TimeoutException:
        pass

    reloads = 0
    for _ in range(8):
        if not _is_aws_waf_challenge(driver):
            return

        # The Begin screen shows up first, and can show up again later, so
        # check for it on every attempt.
        begin_buttons = [
            b
            for b in driver.find_elements(By.ID, "amzn-captcha-verify-button")
            if b.is_displayed()
        ]
        if begin_buttons and not driver.find_elements(By.ID, "amzn-grid-instructions"):
            _click_element(driver, begin_buttons[0])

        # Wait for the puzzle grid or challenge clearance. Don't count the
        # Begin button here: it stays visible for a moment after being clicked.
        try:
            WebDriverWait(driver, 20).until(
                lambda d: not _is_aws_waf_challenge(d)
                or (
                    bool(d.find_elements(By.ID, "amzn-grid-instructions"))
                    and _confirm_ready(d)
                )
            )
        except TimeoutException:
            pass

        if not _is_aws_waf_challenge(driver):
            return

        # still on the Begin screen (click didn't take)? retry Begin next time
        if not driver.find_elements(By.ID, "amzn-grid-instructions"):
            continue

        data_url = None
        try:
            instr_els = driver.find_elements(By.ID, "amzn-grid-instructions")
            cells = driver.find_elements(By.CSS_SELECTOR, "button.amzn-grid-cell")
            canvases = driver.find_elements(
                By.CSS_SELECTOR, "#captcha-container canvas"
            )

            # If AWS WAF served a non-3x3 puzzle type, or is stuck loading,
            # refresh for a new grid puzzle
            if (
                not instr_els
                or len(cells) != 9
                or not canvases
                or not _confirm_ready(driver)
            ):
                refresh_btns = driver.find_elements(By.ID, "amzn-btn-refresh-internal")
                if refresh_btns:
                    _click_element(driver, refresh_btns[0])
                    time.sleep(1.5)
                elif reloads < 2:
                    reloads += 1
                    driver.refresh()
                    time.sleep(1.5)
                continue

            instruction = instr_els[0].text.strip()
            time.sleep(0.5)
            data_url = driver.execute_script(
                "return arguments[0].toDataURL('image/png');", canvases[0]
            )
            if not data_url or "," not in data_url:
                time.sleep(0.5)
                continue

            canvas_b64 = data_url.split(",", 1)[1]
            selected = _solve_grid_captcha_vision(canvas_b64, instruction)

            # Re-query cells right before clicking in case DOM updated
            cells = driver.find_elements(By.CSS_SELECTOR, "button.amzn-grid-cell")
            if len(cells) != 9 or not selected:
                continue

            for num in selected:
                _click_element(driver, cells[num - 1])
                time.sleep(0.15)

            verify_btn = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.ID, "amzn-btn-verify-internal"))
            )
            _click_element(driver, verify_btn)
        except (
            StaleElementReferenceException,
            TimeoutException,
            WebDriverException,
        ):
            time.sleep(1.0)
            continue

        # Wait for either the WAF page to clear and reload the target page,
        # or for Confirm to come back after Loading. A wrong answer swaps in a
        # new puzzle, which the next attempt solves.
        def _cleared_or_settled(d) -> bool:
            if not _is_aws_waf_challenge(d):
                return True
            return _confirm_ready(d)

        time.sleep(1.0)
        try:
            WebDriverWait(driver, 30).until(_cleared_or_settled)
        except TimeoutException:
            pass

        if not _is_aws_waf_challenge(driver):
            # Give the redirected 7digital page a moment to populate
            time.sleep(0.5)
            return

    if _allow_reload and _is_aws_waf_challenge(driver):
        # last resort: reload the page for a fresh challenge and solve again once
        driver.refresh()
        time.sleep(2.0)
        solve_aws_waf_captcha(driver, _allow_reload=False)
        return

    raise TimeoutException("7digital AWS WAF captcha not cleared after retries")


def solve_client_challenge(driver) -> None:
    """If Fastly image captcha is showing, solve via vision and submit."""
    # wrong answers refresh the captcha; try a few times
    for _ in range(5):
        if "captchaImage" not in driver.page_source:
            return

        img = driver.find_element(By.ID, "captchaImage")
        src = img.get_attribute("src") or ""
        match = re.match(r"data:image/(w+);base64,(.+)", src, re.DOTALL)
        if not match:
            raise ValueError(f"captcha image not data-url: {src[:80]!r}")

        mime = match.group(1)
        image_b64 = match.group(2)
        answer = _read_captcha_text(image_b64, mime)

        try:
            answer_box = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.ID, "capInput"))
            )
            answer_box.clear()
            answer_box.send_keys(answer)
            submit = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.ID, "capSubmit"))
            )
            _click_element(driver, submit)
        except (TimeoutException, WebDriverException):
            continue

        try:
            WebDriverWait(driver, 20).until(
                lambda d: "captchaImage" not in d.page_source
                and "Client Challenge" not in d.title
            )
            return
        except TimeoutException:
            continue

    raise TimeoutException("7digital captcha not cleared after retries")


def wait_for_7digital_page(driver, timeout: int = 120) -> None:
    """Wait out challenge or solve image/AWS WAF captcha, then settle."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _is_aws_waf_challenge(driver):
            solve_aws_waf_captcha(driver)
            continue
        if "captchaImage" in driver.page_source:
            solve_client_challenge(driver)
            continue
        if "Client Challenge" in driver.page_source or "Client Challenge" in (
            driver.title or ""
        ):
            time.sleep(0.5)
            continue
        return
    # last try: solve if still captcha
    if _is_aws_waf_challenge(driver):
        solve_aws_waf_captcha(driver)
    if "captchaImage" in driver.page_source:
        solve_client_challenge(driver)
    if (
        _is_aws_waf_challenge(driver)
        or "Client Challenge" in (driver.title or "")
        or "captchaImage" in driver.page_source
    ):
        raise TimeoutException("7digital challenge not cleared")


def string_match(a: str, b: str) -> bool:
    def process_string(s: str) -> str:
        s = s.lower()
        s = s.strip()
        s = re.sub(r"[^a-z0-9\s]", " ", s)
        s = s.replace("explicit", "")
        s = re.sub(r"\s+", " ", s)
        s = s.strip()
        return s

    processed_a = process_string(a)
    processed_b = process_string(b)

    return processed_a == processed_b


def _url_matches_artist(url: str, artist: str) -> bool:
    """Check if a 7digital /artist/<slug>/release/... URL matches the requested artist."""
    match = re.search(r"/artist/([^/]+)/", url)
    if not match:
        return False
    slug = re.sub(r"[^a-z0-9]+", " ", match.group(1).lower()).strip()
    norm_artist = re.sub(r"[^a-z0-9]+", " ", artist.lower()).strip()
    if not norm_artist:
        return False
    return slug == norm_artist or slug.startswith(f"{norm_artist} ")


def _is_junk_link_text(text: str) -> bool:
    """Check if a link text is a format/price indicator rather than a content title."""
    return (
        "FLAC" in text
        or "MP3" in text
        or text.startswith("From $")
        or text.startswith("From £")
    )


def search_album_for_track(driver, album_url: str, track_title: str) -> bool:
    """Search within an album page for a specific track title"""
    try:
        driver.get(album_url)
        wait_for_7digital_page(driver)

        soup = BeautifulSoup(driver.page_source, "html.parser")

        # Look for track listings on the album page
        track_elements = soup.find_all(["span", "div", "a"])

        for element in track_elements:
            element_text = element.get_text(strip=True)
            if element_text and string_match(element_text, track_title):
                return True

        return False
    except Exception:
        return False


def search_7digital(artist: str, title: str, driver=None) -> List[Dict]:
    """Search 7digital for tracks/albums, checking albums for specific tracks"""
    if driver is None:
        driver = create_stealth_driver()

    # Navigate to search page with combined query
    query = f"{artist} {title}"
    search_url = f"https://us.7digital.com/search?q={quote_plus(query)}"
    driver.get(search_url)
    wait_for_7digital_page(driver)

    # Parse the page content
    soup = BeautifulSoup(driver.page_source, "html.parser")

    # Separate albums and tracks from results
    albums = []
    tracks = []

    links = soup.find_all("a", href=True)

    for link in links:
        href = link.get("href", "")
        if not href or not isinstance(href, str):
            continue
        if any(path in href for path in ["/artist/", "/album/", "/track/"]):
            if href.startswith("/"):
                full_url = f"https://us.7digital.com{href}"
            else:
                full_url = href

            # Remove query parameters
            if "?" in full_url:
                full_url = full_url.split("?")[0]

            link_title = link.get_text(strip=True)
            if link_title and len(link_title) > 0:
                result = {
                    "title": link_title,
                    "url": full_url,
                    "source": "7digital",
                }

                # Categorize as album or track based on URL pattern
                if "/release/" in full_url:
                    albums.append(result)
                else:
                    tracks.append(result)

    # Remove duplicates from albums, preferring meaningful titles over
    # format/price indicators like "16-bit FLAC" or "From $1.49"
    seen_album_urls: dict[str, dict] = {}
    for album in albums:
        url = album["url"]
        if url not in seen_album_urls:
            seen_album_urls[url] = album
        elif _is_junk_link_text(
            seen_album_urls[url]["title"]
        ) and not _is_junk_link_text(album["title"]):
            seen_album_urls[url] = album
    unique_albums = list(seen_album_urls.values())

    # Check if any album title matches the search title (user searching for album)
    matching_albums = [a for a in unique_albums if string_match(a["title"], title)]
    if matching_albums:
        artist_matches = [
            a for a in matching_albums if _url_matches_artist(a["url"], artist)
        ]
        if artist_matches:
            matching_albums = artist_matches
        # Prefer non-explicit versions
        non_explicit = [
            a
            for a in matching_albums
            if "explicit" not in a["title"].lower()
            and "explicit" not in a["url"].lower()
        ]
        if non_explicit:
            return [non_explicit[0]]
        return [matching_albums[0]]

    # Search top 10 albums for the track, preferring non-explicit versions
    found_albums = []
    for album in unique_albums[:10]:
        if search_album_for_track(driver, album["url"], title):
            found_albums.append(album)

    if found_albums:
        # Prefer non-explicit versions if multiple are found
        non_explicit = []
        for album in found_albums:
            title_has_explicit = "explicit" in album["title"].lower()
            url_has_explicit = "explicit" in album["url"].lower()
            if not title_has_explicit and not url_has_explicit:
                non_explicit.append(album)

        if non_explicit:
            return [non_explicit[0]]
        else:
            return [found_albums[0]]

    # If no album contains the track, return track results or any results
    if tracks:
        return tracks[:10]
    elif unique_albums:
        return unique_albums[:10]
    else:
        # Fallback: No results found, search for artist only
        return search_artist_albums_for_track(driver, artist, title)


def search_artist_albums_for_track(driver, artist: str, title: str) -> List[Dict]:
    """Fallback search: search for artist only and check their albums and singles for the track"""
    try:
        # Search for just the artist name
        search_url = f"https://us.7digital.com/search?q={quote_plus(artist)}"
        driver.get(search_url)
        wait_for_7digital_page(driver)

        soup = BeautifulSoup(driver.page_source, "html.parser")

        # Find all release links and categorize them
        links = soup.find_all("a", href=True)
        albums = []
        singles = []

        for link in links:
            href = link.get("href", "")
            if not href or not isinstance(href, str):
                continue
            if "/release/" in href:
                if href.startswith("/"):
                    full_url = f"https://us.7digital.com{href}"
                else:
                    full_url = href

                # Remove query parameters
                if "?" in full_url:
                    full_url = full_url.split("?")[0]

                link_title = link.get_text(strip=True)
                if link_title and len(link_title) > 0:
                    release = {
                        "title": link_title,
                        "url": full_url,
                        "source": "7digital",
                    }

                    # Categorize as single or album based on title patterns
                    title_lower = link_title.lower()
                    is_single = any(
                        keyword in title_lower
                        for keyword in [
                            "single",
                            "- single",
                            "ep",
                            "- ep",
                            "remix",
                            "- remix",
                            "feat.",
                            "feat ",
                            "vs.",
                            "vs ",
                            "ft.",
                            "ft ",
                        ]
                    )

                    if is_single:
                        singles.append(release)
                    else:
                        albums.append(release)

        # Remove duplicates from both lists
        albums = remove_duplicates(albums)
        singles = remove_duplicates(singles)

        # Alternate between albums and singles: album1, single1, album2, single2, etc.
        max_items = max(len(albums), len(singles))

        for i in range(max_items):
            # Check album at index i
            if i < len(albums):
                if check_release_for_track(driver, albums[i], artist, title):
                    return [albums[i]]

            # Check single at index i
            if i < len(singles):
                if check_release_for_track(driver, singles[i], artist, title):
                    return [singles[i]]

        # No releases contained the track
        return []

    except Exception:
        return []


def remove_duplicates(releases: List[Dict]) -> List[Dict]:
    """Remove duplicate releases based on URL"""
    seen_urls = set()
    unique_releases = []
    for release in releases:
        if release["url"] not in seen_urls:
            seen_urls.add(release["url"])
            unique_releases.append(release)
    return unique_releases


def check_release_for_track(driver, release: Dict, artist: str, title: str) -> bool:
    """Check if a release (album or single) is by the artist and contains the track"""
    try:
        driver.get(release["url"])
        wait_for_7digital_page(driver)

        soup = BeautifulSoup(driver.page_source, "html.parser")

        # Check if this release is actually by the artist we're looking for
        artist_found = False

        # Look for artist links or mentions
        artist_links = soup.find_all("a", href=True)
        for artist_link in artist_links:
            artist_href = artist_link.get("href", "")
            if (
                artist_href
                and isinstance(artist_href, str)
                and "/artist/" in artist_href
            ):
                artist_text = artist_link.get_text(strip=True)
                if string_match(artist_text, artist):
                    artist_found = True
                    break

        # If we can't find artist links, check page text
        if not artist_found:
            page_text = soup.get_text().lower()
            if artist.lower() in page_text:
                artist_found = True

        # If this is the right artist, check for the track
        if artist_found:
            # For singles, check if the release title matches the track title
            if string_match(release["title"], title):
                return True

            # For albums (or if title doesn't match), search within the release for the track
            return search_album_for_track(driver, release["url"], title)

    except Exception:
        return False

    return False


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        print("Usage: python3 ./sevendigital_search.py artist title")
        sys.exit(1)

    artist = sys.argv[1]
    title = sys.argv[2]

    results = search_7digital(artist, title)
    for result in results:
        print(result["url"])

import json
import time
from typing import Dict, List
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from stealth_driver import create_stealth_driver


def get_beatport_page(url: str) -> str:
    for _ in range(3):
        driver = create_stealth_driver()
        try:
            driver.get(url)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                html = driver.page_source
                if "__NEXT_DATA__" in html:
                    return html
                time.sleep(0.5)
        finally:
            driver.quit()
    raise RuntimeError(f"Beatport challenge did not clear for {url}")


def search_beatport(query: str) -> List[Dict]:
    """Search Beatport for tracks/albums"""
    search_url = f"https://www.beatport.com/search?q={quote_plus(query)}"

    for _ in range(3):
        try:
            soup = BeautifulSoup(get_beatport_page(search_url), "html.parser")
            results = []

            script_tag = soup.find("script", {"id": "__NEXT_DATA__"})
            if not script_tag or not script_tag.string:
                continue

            json_data = json.loads(script_tag.string)

            props = json_data.get("props", {})
            page_props = props.get("pageProps", {})
            dehydrated_state = page_props.get("dehydratedState", {})
            queries = dehydrated_state.get("queries", [])

            for query_data in queries:
                state = query_data.get("state", {})
                data = state.get("data", {})
                tracks = data.get("tracks", {})
                track_data = tracks.get("data", [])

                if not track_data:
                    continue

                for track in track_data[:10]:
                    try:
                        track_name = track.get("track_name", "")
                        track_id = track.get("track_id", "")

                        artists = track.get("artists", [])
                        artist_name = (
                            artists[0].get("artist_name", "Unknown")
                            if artists
                            else "Unknown"
                        )

                        url = f"https://www.beatport.com/track/{track_name.lower().replace(' ', '-')}/{track_id}"

                        price_info = track.get("price", {})
                        price_display = price_info.get("display", "")

                        results.append(
                            {
                                "title": track_name,
                                "artist": artist_name,
                                "url": url,
                                "site": "beatport",
                                "price": price_display,
                                "track_id": track_id,
                            }
                        )
                    except Exception:
                        continue
                break

            return results
        except Exception as e:
            print(f"Error searching Beatport: {e}")
            continue

    return []


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        print("Usage: python3 ./beatport_search.py artist title")
        sys.exit(1)

    artist = sys.argv[1]
    title = sys.argv[2]

    results = search_beatport(artist + " " + title)
    for result in results:
        print(result["url"])

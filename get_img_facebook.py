import re

import requests
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from stealth_driver import create_stealth_driver


REQUEST_TIMEOUT = 20


def get_image_facebook(link: str, driver=None) -> bytes:
    if driver is None:
        driver = create_stealth_driver(headless=True)

    driver.get(link)

    wait = WebDriverWait(driver, 20)
    wait.until(
        EC.presence_of_element_located((By.CSS_SELECTOR, 'img[src*="scontent"]'))
    )

    html_content = driver.page_source

    pattern = r'src="(https://scontent[^"]*\.fbcdn\.net[^"]*\.(png|jpg|jpeg|avif|webp)[^"]*)"'
    match = re.search(pattern, html_content)

    if not match:
        raise ValueError("Could not find Facebook image in page")

    image_url = match.group(1)
    image_url = image_url.replace("&amp;", "&")

    image_response = requests.get(image_url, timeout=REQUEST_TIMEOUT)
    image_response.raise_for_status()

    return image_response.content


if __name__ == "__main__":
    result = get_image_facebook(
        "https://www.facebook.com/photo.php?fbid=702833892070592&id=100070319619722&set=a.247825724238080"
    )
    # imported here so agentic mode works on machines without tkinter
    from art_selector import CoverArtSelector

    selector = CoverArtSelector([result])
    selected_index = selector.show_selection_window()

from io import BytesIO
import os

from PIL import Image
import requests
import yaml


DEFAULT_SOUNDSLURP_URL = "https://api.soundslurp.com"


class TempHostError(Exception):
    pass


def scale_down_image(image_bytes: bytes) -> bytes:
    img = Image.open(BytesIO(image_bytes))
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGB")
    img = img.resize((300, 300), Image.Resampling.LANCZOS)
    output = BytesIO()
    img.save(output, format="JPEG", quality=85)
    return output.getvalue()


def load_soundslurp_config() -> tuple[str, str]:
    secrets = {}
    secrets_path = os.environ.get("SOUNDSCRAPE_SECRETS_PATH", "secrets.yaml")
    if os.path.exists(secrets_path):
        with open(secrets_path, "r") as f:
            loaded = yaml.safe_load(f)
        # an empty yaml file loads as None
        if loaded is not None:
            secrets = loaded

    base_url = os.environ.get("SOUNDSLURP_TEMP_IMAGE_URL")
    if not base_url:
        base_url = secrets.get("soundslurp_temp_image_url")
    if not base_url:
        base_url = DEFAULT_SOUNDSLURP_URL

    token = os.environ.get("SOUNDSLURP_TEMP_IMAGE_TOKEN")
    if not token:
        token = secrets.get("soundslurp_temp_image_token")
    if not token:
        raise TempHostError(
            "no soundslurp temp image token: set SOUNDSLURP_TEMP_IMAGE_TOKEN "
            f"or soundslurp_temp_image_token in {secrets_path}"
        )

    return base_url, token


def upload_soundslurp(
    image_bytes: bytes, base_url: str | None = None, token: str | None = None
) -> str:
    if base_url is None or token is None:
        config_url, config_token = load_soundslurp_config()
        if base_url is None:
            base_url = config_url
        if token is None:
            token = config_token

    endpoint = base_url.rstrip("/") + "/api/temp-images"
    try:
        response = requests.post(
            endpoint,
            data=image_bytes,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "image/jpeg",
            },
            timeout=30,
        )
    except requests.RequestException as e:
        raise TempHostError(f"soundslurp upload to {endpoint} failed: {e}") from e

    if response.status_code not in (200, 201):
        raise TempHostError(
            f"soundslurp upload to {endpoint} failed: "
            f"HTTP {response.status_code} - {response.text[:200]}"
        )

    try:
        payload = response.json()
    except ValueError as e:
        raise TempHostError(
            f"soundslurp upload to {endpoint} returned invalid JSON: "
            f"{response.text[:200]}"
        ) from e

    if not isinstance(payload, dict):
        raise TempHostError(f"soundslurp upload to {endpoint} returned {payload!r}")
    url = payload.get("url")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        raise TempHostError(
            f"soundslurp upload to {endpoint} returned bad url: {url!r}"
        )
    return url


def upload_temp_image(image_path: str) -> str:
    with open(image_path, "rb") as f:
        image_bytes = f.read()
    return upload_soundslurp(scale_down_image(image_bytes))

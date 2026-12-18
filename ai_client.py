import os
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel
import yaml


OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# cheap models that support structured outputs. checked against OpenRouter's
# /api/v1/models catalog. set SOUNDSCRAPE_AI_TEXT_MODEL, SOUNDSCRAPE_AI_WEB_MODEL,
# or SOUNDSCRAPE_AI_VISION_MODEL to another id, or to an OpenRouter preset
# like "@preset/soundscrape".
DEFAULT_TEXT_MODEL = "google/gemini-2.5-flash-lite"
DEFAULT_WEB_MODEL = "google/gemini-3.1-flash-lite"
DEFAULT_VISION_MODEL = "google/gemini-3.1-flash-lite"

SchemaT = TypeVar("SchemaT", bound=BaseModel)


def text_model() -> str:
    model = os.environ.get("SOUNDSCRAPE_AI_TEXT_MODEL")
    if model:
        return model
    return DEFAULT_TEXT_MODEL


def web_model() -> str:
    model = os.environ.get("SOUNDSCRAPE_AI_WEB_MODEL")
    if model:
        return model
    return DEFAULT_WEB_MODEL


def vision_model() -> str:
    model = os.environ.get("SOUNDSCRAPE_AI_VISION_MODEL")
    if model:
        return model
    return DEFAULT_VISION_MODEL


def get_ai_client() -> OpenAI:
    with open(os.environ.get("SOUNDSCRAPE_SECRETS_PATH", "secrets.yaml"), "r") as f:
        config = yaml.safe_load(f)
        api_key = config["openrouter_api_key"]

    return OpenAI(api_key=api_key, base_url=OPENROUTER_BASE_URL, timeout=180)


def _response_text(response) -> str:
    text = response.choices[0].message.content
    if not isinstance(text, str):
        raise ValueError("No response from AI")
    text = text.strip()
    if not text:
        raise ValueError("No response from AI")
    return text


def chat_text(prompt: str) -> str:
    client = get_ai_client()
    response = client.chat.completions.create(
        model=text_model(),
        messages=[{"role": "user", "content": prompt}],
    )
    return _response_text(response)


def _parse(model: str, messages: list, schema: type[SchemaT]) -> SchemaT:
    client = get_ai_client()
    completion = client.chat.completions.parse(
        model=model,
        messages=messages,
        response_format=schema,
        extra_body={"provider": {"require_parameters": True}},
    )
    parsed = completion.choices[0].message.parsed
    if not isinstance(parsed, schema):
        raise ValueError("Invalid response format from AI")
    return parsed


def chat_parse(prompt: str, schema: type[SchemaT]) -> SchemaT:
    return _parse(text_model(), [{"role": "user", "content": prompt}], schema)


def vision_text(image_b64: str, mime: str, prompt: str) -> str:
    client = get_ai_client()
    response = client.chat.completions.create(
        model=vision_model(),
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/{mime};base64,{image_b64}"},
                    },
                ],
            }
        ],
    )
    return _response_text(response)


def vision_parse(content_parts: list, schema: type[SchemaT]) -> SchemaT:
    return _parse(
        vision_model(),
        [{"role": "user", "content": content_parts}],
        schema,
    )


def web_search(prompt: str) -> str:
    # only web-search backend. swap this body for serpapi, brave, or tavily later.
    client = get_ai_client()
    response = client.chat.completions.create(
        model=web_model(),
        messages=[{"role": "user", "content": prompt}],
        extra_body={"plugins": [{"id": "web"}]},
    )
    return _response_text(response)

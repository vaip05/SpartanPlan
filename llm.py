import base64
import io
import json
import re

from openai import OpenAI
from PIL import Image

from config import ASI1_API_KEY, ASI1_BASE_URL, TEXT_MODEL, VISION_MODEL

client = OpenAI(base_url=ASI1_BASE_URL, api_key=ASI1_API_KEY)

# Phone screenshots are far larger than the model needs. Shrink the long side
# so a real listing still fits comfortably in the request.
MAX_IMAGE_SIDE = 1600


def parse_json_object(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"Model did not return JSON: {text[:200]}")
    return json.loads(text[start : end + 1])


def prepare_image(image_b64: str) -> tuple[str, str]:
    img = Image.open(io.BytesIO(base64.b64decode(image_b64)))
    img = img.convert("RGB")
    if max(img.size) > MAX_IMAGE_SIDE:
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode(), "image/jpeg"


def vision_json(
    system_prompt: str,
    user_text: str,
    image_b64: str,
    mime_type: str,
    response_format: dict | None = None,
) -> dict:
    """Blocking call; run it with asyncio.to_thread from agent handlers."""
    image_b64, mime_type = prepare_image(image_b64)
    response = client.chat.completions.create(
        model=VISION_MODEL,
        temperature=0,
        # asi1 reasons by default, and that thinking shares this budget.
        # Low effort leaves the tokens for the JSON itself.
        max_tokens=4000,
        extra_body={"reasoning_effort": "low"},
        response_format=response_format,
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                    },
                ],
            },
        ],
    )
    return parse_json_object(response.choices[0].message.content or "")


def text_json(
    system_prompt: str,
    user_text: str,
    response_format: dict | None = None,
) -> dict:
    """Blocking text-only JSON call; run with asyncio.to_thread from handlers."""
    response = client.chat.completions.create(
        model=TEXT_MODEL,
        temperature=0,
        max_tokens=4000,
        extra_body={"reasoning_effort": "low"},
        response_format=response_format,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
    )
    return parse_json_object(response.choices[0].message.content or "")

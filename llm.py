import json
import re

from openai import OpenAI

from config import ASI1_API_KEY, ASI1_BASE_URL, VISION_MODEL

client = OpenAI(base_url=ASI1_BASE_URL, api_key=ASI1_API_KEY)


def parse_json_object(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"Model did not return JSON: {text[:200]}")
    return json.loads(text[start : end + 1])


def vision_json(system_prompt: str, user_text: str, image_b64: str, mime_type: str) -> dict:
    """Blocking call; run it with asyncio.to_thread from agent handlers."""
    response = client.chat.completions.create(
        model=VISION_MODEL,
        temperature=0,
        max_tokens=1500,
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

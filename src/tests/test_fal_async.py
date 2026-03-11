from __future__ import annotations

import argparse
import asyncio
import os
from base64 import b64decode
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import fal_client
from dotenv import load_dotenv

ALLOWED_ASPECT_RATIOS = [
    "auto",
    "21:9",
    "16:9",
    "3:2",
    "4:3",
    "5:4",
    "1:1",
    "4:5",
    "3:4",
    "2:3",
    "9:16",
    "4:1",
    "1:4",
    "8:1",
    "1:8",
]


def _resolve_env(*names: str) -> str:
    """Returns the first non-empty environment variable value."""

    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def _find_first_url(data: Any) -> str | None:
    """Finds first URL in nested Fal result payload."""

    if isinstance(data, str) and data.startswith("http"):
        return data

    if isinstance(data, dict):
        for key in ["url", "image_url", "href"]:
            value = data.get(key)
            if isinstance(value, str) and value.startswith("http"):
                return value
        for value in data.values():
            found = _find_first_url(value)
            if found:
                return found

    if isinstance(data, list):
        for item in data:
            found = _find_first_url(item)
            if found:
                return found

    return None


def _find_first_base64(data: Any) -> str | None:
    """Finds first base64 image payload in nested Fal result payload."""

    if isinstance(data, dict):
        for key in ["image_base64", "b64", "base64", "data"]:
            value = data.get(key)
            if isinstance(value, str) and len(value) > 100:
                return value
        for value in data.values():
            found = _find_first_base64(value)
            if found:
                return found

    if isinstance(data, list):
        for item in data:
            found = _find_first_base64(item)
            if found:
                return found

    return None


def _extract_image_bytes(result: Any) -> bytes:
    """Extracts image bytes from Fal result (url or base64)."""

    url = _find_first_url(result)
    if url:
        with urlopen(url, timeout=60) as response:
            return response.read()

    b64 = _find_first_base64(result)
    if b64:
        return b64decode(b64)

    raise RuntimeError("No image payload found in Fal response")


async def main() -> None:
    """Runs one async Fal generation and writes output image."""

    parser = argparse.ArgumentParser(description="Simple async Fal image generation test")
    parser.add_argument("--prompt", required=True, help="Prompt for image generation")
    parser.add_argument("--model", default="fal-ai/nano-banana-2", help="Fal model id")
    parser.add_argument("--aspect-ratio", default="1:1", choices=ALLOWED_ASPECT_RATIOS)
    parser.add_argument("--out", default="outputs/test_fal_async.png", help="Output PNG path")
    args = parser.parse_args()

    load_dotenv()
    fal_key = _resolve_env("FAL_AI_API_KEY", "FAL_KEY")
    if not fal_key:
        raise RuntimeError("Missing Fal key. Set FAL_AI_API_KEY or FAL_KEY in .env")

    os.environ["FAL_KEY"] = fal_key

    arguments = {
        "prompt": args.prompt,
        "aspect_ratio": args.aspect_ratio,
    }

    print(f"Submitting async request to model: {args.model}")
    handler = await fal_client.submit_async(args.model, arguments=arguments)
    print("Waiting for completion with await handler.get() ...")
    result = await handler.get()
    print("Generation completed.")

    image_bytes = _extract_image_bytes(result)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(image_bytes)
    print(f"Saved image to: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())

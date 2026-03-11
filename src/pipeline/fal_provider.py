from __future__ import annotations

import asyncio
from base64 import b64decode
import logging
from typing import Any
from urllib.request import urlopen

import fal_client

logger = logging.getLogger(__name__)

ALLOWED_ASPECT_RATIOS = {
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
}


class FalImageGenerator:
    """Minimal Fal.AI adapter for generating ad images and returning raw bytes."""

    def __init__(self, model_id: str, timeout_seconds: int = 120, max_retries: int = 3) -> None:
        self.model_id = model_id
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    async def generate_image(self, prompt: str, aspect_ratio: str) -> bytes:
        """Generates an image from prompt and aspect ratio with timeout/retry guards."""

        if aspect_ratio not in ALLOWED_ASPECT_RATIOS:
            raise ValueError(
                f"Unsupported aspect_ratio '{aspect_ratio}'. Allowed: {sorted(ALLOWED_ASPECT_RATIOS)}"
            )

        arguments = {
            "prompt": prompt,
            "aspect_ratio": aspect_ratio,
        }

        last_error: Exception | None = None

        # Reuse a bounded retry loop because Fal can return transient overload errors.
        for attempt in range(1, self.max_retries + 2):
            try:
                logger.info(
                    "Submitting Fal request (attempt=%d/%d, model=%s, aspect_ratio=%s)",
                    attempt,
                    self.max_retries + 1,
                    self.model_id,
                    aspect_ratio,
                )
                handler = await fal_client.submit_async(self.model_id, arguments=arguments)
                request_id = getattr(handler, "request_id", "unknown")
                logger.info("Fal request queued: request_id=%s", request_id)

                result = await asyncio.wait_for(handler.get(), timeout=self.timeout_seconds)
                logger.info("Fal request completed: request_id=%s", request_id)

                image_bytes = _extract_image_bytes(result)
                if not image_bytes:
                    raise RuntimeError("Fal.AI did not return an image payload in a supported format")
                return image_bytes
            except asyncio.TimeoutError:
                last_error = RuntimeError(
                    f"Fal generation timed out after {self.timeout_seconds}s (attempt {attempt})"
                )
                logger.warning("%s", last_error)
            except Exception as error:
                last_error = error
                logger.warning("Fal generation attempt %d failed: %s", attempt, error)

            if attempt <= self.max_retries:
                backoff_seconds = _compute_backoff_seconds(last_error, attempt)
                logger.info("Retrying Fal request in %.1fs", backoff_seconds)
                await asyncio.sleep(backoff_seconds)

        raise RuntimeError(f"Fal generation failed after retries: {last_error}")


def _compute_backoff_seconds(error: Exception | None, attempt: int) -> float:
    """Computes retry backoff with stronger delay for transient provider overloads."""

    if _is_transient_overload_error(error):
        # Give the provider queue time to recover when overloaded.
        return min(30.0, 6.0 * attempt)
    return min(10.0, 1.5 * attempt)


def _is_transient_overload_error(error: Exception | None) -> bool:
    """Detects Fal transient overload signals from error payload text."""

    if error is None:
        return False
    lowered = str(error).lower()
    return "temporarily overloaded" in lowered or "downstream_service_error" in lowered


def _extract_image_bytes(result: Any) -> bytes | None:
    """Extracts image bytes from common Fal response formats."""

    url = _find_first_url(result)
    if url:
        with urlopen(url, timeout=30) as response:
            return response.read()

    b64 = _find_first_base64(result)
    if b64:
        return b64decode(b64)

    return None


def _find_first_url(data: Any) -> str | None:
    """Recursively finds first likely image URL in nested result payloads."""

    if isinstance(data, str) and data.startswith("http"):
        return data

    if isinstance(data, dict):
        for key in ["url", "image_url", "href"]:
            value = data.get(key)
            if isinstance(value, str) and value.startswith("http"):
                return value
        for value in data.values():
            candidate = _find_first_url(value)
            if candidate:
                return candidate

    if isinstance(data, list):
        for item in data:
            candidate = _find_first_url(item)
            if candidate:
                return candidate

    return None


def _find_first_base64(data: Any) -> str | None:
    """Recursively finds first likely base64 image string in nested payloads."""

    if isinstance(data, dict):
        for key in ["image_base64", "b64", "base64", "data"]:
            value = data.get(key)
            if isinstance(value, str) and len(value) > 100:
                return value
        for value in data.values():
            candidate = _find_first_base64(value)
            if candidate:
                return candidate

    if isinstance(data, list):
        for item in data:
            candidate = _find_first_base64(item)
            if candidate:
                return candidate

    return None

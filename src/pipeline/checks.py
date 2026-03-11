from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@dataclass
class LegalCheckResult:
    """Structured legal check output for campaign message compliance."""

    is_legal: bool
    matched_terms: list[str]
    reason: str
    source: str


def check_message_legal(
    text: str,
    prohibited_words: list[str],
    model: str = "gpt-4.1-mini",
    timeout_seconds: int = 25,
) -> LegalCheckResult:
    """Checks legal compliance via model-first binary JSON response with fallback."""

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return _fallback_rule_check(text, prohibited_words, "OPENAI_API_KEY missing")

    schema = {
        "name": "legal_binary_check",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "is_legal": {"type": "boolean"},
                "matched_terms": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string"},
            },
            "required": ["is_legal", "matched_terms", "reason"],
            "additionalProperties": False,
        },
    }

    prompt = (
        "You are a legal content safety checker for ad copy. "
        "Classify whether the message is legally compliant against the prohibited terms list. "
        "Return strict JSON only.\n\n"
        f"Message:\n{text}\n\n"
        f"Prohibited terms:\n{prohibited_words}\n\n"
        "Rules:\n"
        "1) is_legal=true only if no prohibited term or close variant is present.\n"
        "2) matched_terms must include terms from the prohibited list that were triggered.\n"
        "3) reason must be concise."
    )

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Return only valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "response_format": {"type": "json_schema", "json_schema": schema},
    }

    request = Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            payload = json.loads(response.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
        parsed = json.loads(content)

        is_legal = bool(parsed["is_legal"])
        matched_terms = [str(term) for term in parsed.get("matched_terms", [])]
        reason = str(parsed.get("reason", ""))

        return LegalCheckResult(
            is_legal=is_legal,
            matched_terms=matched_terms,
            reason=reason,
            source="openai-model",
        )
    except (HTTPError, URLError, TimeoutError, KeyError, ValueError, json.JSONDecodeError) as error:
        return _fallback_rule_check(text, prohibited_words, f"openai check failed: {error}")


def find_prohibited_terms(text: str, prohibited_words: list[str]) -> list[str]:
    """Returns prohibited terms found in text using normalized matching."""

    normalized_text = _normalize_text(text)
    matches: list[str] = []

    for term in prohibited_words:
        normalized_term = _normalize_text(term)
        if normalized_term and normalized_term in normalized_text:
            matches.append(term)

    return matches


def _normalize_text(value: str) -> str:
    """Normalizes text by lowercasing and collapsing non-alphanumeric characters."""

    lowered = value.lower()
    cleaned = re.sub(r"[^a-z0-9]+", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


def _fallback_rule_check(text: str, prohibited_words: list[str], reason: str) -> LegalCheckResult:
    """Fallback deterministic check when model-based check cannot be used."""

    matches = find_prohibited_terms(text, prohibited_words)
    return LegalCheckResult(
        is_legal=not bool(matches),
        matched_terms=matches,
        reason=reason,
        source="fallback-rules",
    )

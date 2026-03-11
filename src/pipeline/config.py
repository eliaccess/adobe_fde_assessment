from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

import yaml


@dataclass
class AppConfig:
    """Application configuration loaded from config file with safe defaults."""

    prohibited_words: list[str]
    default_ratios: list[str]
    allowed_aspect_ratios: list[str]
    ratio_dimensions: dict[str, tuple[int, int]]
    fal_model: str
    fal_timeout: int
    fal_retries: int
    legal_model: str
    dbx_assets_root: str
    dbx_out_root: str


def load_app_config(file_path: str | Path) -> AppConfig:
    """Loads app configuration from YAML/JSON file or defaults when file is missing."""

    path = Path(file_path)
    defaults = _default_config_data()

    if not path.exists():
        data = defaults
    else:
        content = path.read_text(encoding="utf-8")
        suffix = path.suffix.lower()
        if suffix in {".yaml", ".yml"}:
            loaded = yaml.safe_load(content) or {}
        elif suffix == ".json":
            loaded = json.loads(content)
        else:
            raise ValueError("Config file must be .json, .yaml, or .yml")

        data = _deep_merge(defaults, loaded)

    return _validate_config(data)


def _validate_config(data: dict[str, Any]) -> AppConfig:
    """Validates config fields and normalizes output dataclass."""

    prohibited_words = [str(v).strip() for v in data.get("prohibited_words", []) if str(v).strip()]

    allowed_aspect_ratios = [
        _normalize_ratio_token(v) for v in data.get("allowed_aspect_ratios", []) if str(v).strip()
    ]
    if not allowed_aspect_ratios:
        raise ValueError("allowed_aspect_ratios cannot be empty")

    default_ratios = [_normalize_ratio_token(v) for v in data.get("default_ratios", []) if str(v).strip()]
    if not default_ratios:
        raise ValueError("default_ratios cannot be empty")

    for ratio in default_ratios:
        if ratio not in allowed_aspect_ratios:
            raise ValueError(f"default_ratios contains unsupported ratio: {ratio}")

    ratio_dimensions_raw = data.get("ratio_dimensions", {})
    if not isinstance(ratio_dimensions_raw, dict) or not ratio_dimensions_raw:
        raise ValueError("ratio_dimensions must be a non-empty mapping")

    ratio_dimensions: dict[str, tuple[int, int]] = {}
    for ratio, dims in ratio_dimensions_raw.items():
        normalized_ratio = _normalize_ratio_token(ratio)
        if not isinstance(dims, (list, tuple)) or len(dims) != 2:
            raise ValueError(f"ratio_dimensions['{normalized_ratio}'] must be [width, height]")
        width = int(dims[0])
        height = int(dims[1])
        if width <= 0 or height <= 0:
            raise ValueError(f"ratio_dimensions['{normalized_ratio}'] must contain positive integers")
        ratio_dimensions[normalized_ratio] = (width, height)

    for ratio in default_ratios:
        if ratio not in ratio_dimensions:
            raise ValueError(f"Missing ratio_dimensions entry for default ratio: {ratio}")

    fal_cfg = data.get("fal", {})
    legal_cfg = data.get("legal", {})
    dropbox_cfg = data.get("dropbox", {})

    return AppConfig(
        prohibited_words=prohibited_words,
        default_ratios=default_ratios,
        allowed_aspect_ratios=allowed_aspect_ratios,
        ratio_dimensions=ratio_dimensions,
        fal_model=str(fal_cfg.get("model", "fal-ai/nano-banana-2")),
        fal_timeout=int(fal_cfg.get("timeout", 120)),
        fal_retries=int(fal_cfg.get("retries", 3)),
        legal_model=str(legal_cfg.get("model", "gpt-4.1-mini")),
        dbx_assets_root=str(dropbox_cfg.get("assets_root", "/inputs/assets")),
        dbx_out_root=str(dropbox_cfg.get("output_root", "/outputs")),
    )


def _default_config_data() -> dict[str, Any]:
    """Returns default config dictionary used when no config file is provided."""

    return {
        "prohibited_words": ["guaranteed cure", "free money"],
        "allowed_aspect_ratios": [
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
        ],
        "default_ratios": ["1:1", "9:16", "16:9"],
        "ratio_dimensions": {
            "1:1": [1024, 1024],
            "9:16": [1024, 1792],
            "16:9": [1792, 1024],
        },
        "fal": {
            "model": "fal-ai/nano-banana-2",
            "timeout": 120,
            "retries": 3,
        },
        "legal": {"model": "gpt-4.1-mini"},
        "dropbox": {
            "assets_root": "/inputs/assets",
            "output_root": "/outputs",
        },
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merges two dictionaries with override taking precedence."""

    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _normalize_ratio_token(value: Any) -> str:
    """Normalizes ratio values, including YAML sexagesimal-coerced numbers."""

    text_value = str(value).strip()
    if ":" in text_value:
        return text_value

    # YAML may parse unquoted values like 16:9 as integer 969.
    numeric_to_ratio = {
        "1269": "21:9",
        "969": "16:9",
        "182": "3:2",
        "243": "4:3",
        "304": "5:4",
        "61": "1:1",
        "245": "4:5",
        "184": "3:4",
        "123": "2:3",
        "556": "9:16",
        "241": "4:1",
        "64": "1:4",
        "481": "8:1",
        "68": "1:8",
    }
    return numeric_to_ratio.get(text_value, text_value)

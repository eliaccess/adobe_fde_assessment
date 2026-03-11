from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import json

import yaml


@dataclass
class Product:
    """Represents a product entry from the campaign brief."""

    sku: str
    name: str


@dataclass
class CampaignBrief:
    """Represents the validated campaign brief used by the pipeline."""

    campaign_id: str
    region: str
    audience: str
    message: str
    products: list[Product]
    ratios: list[str]


def load_brief(
    file_path: str | Path,
    default_ratios: list[str],
    allowed_ratios: list[str],
) -> CampaignBrief:
    """Loads and validates a campaign brief from JSON or YAML file."""

    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Brief file does not exist: {path}")

    content = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()

    if suffix in {".yaml", ".yml"}:
        data = yaml.safe_load(content) or {}
    elif suffix == ".json":
        data = json.loads(content)
    else:
        raise ValueError("Brief file must be .json, .yaml, or .yml")

    return _validate_brief(data, default_ratios=default_ratios, allowed_ratios=allowed_ratios)


def _validate_brief(
    data: dict[str, Any],
    default_ratios: list[str],
    allowed_ratios: list[str],
) -> CampaignBrief:
    """Performs light but strict validation for MVP requirements."""

    required_fields = ["region", "audience", "message", "products"]
    missing = [field for field in required_fields if field not in data]
    if missing:
        raise ValueError(f"Missing required brief fields: {', '.join(missing)}")

    products_raw = data.get("products") or []
    if not isinstance(products_raw, list) or len(products_raw) < 2:
        raise ValueError("Brief must include at least 2 products")

    products: list[Product] = []
    for index, item in enumerate(products_raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Product #{index} must be an object")
        sku = str(item.get("sku", "")).strip()
        name = str(item.get("name", "")).strip() or sku
        if not sku:
            raise ValueError(f"Product #{index} is missing 'sku'")
        products.append(Product(sku=sku, name=name))

    ratios = data.get("ratios") or default_ratios
    if not isinstance(ratios, list) or not ratios:
        raise ValueError("ratios must be a non-empty list")

    normalized_ratios: list[str] = []
    for ratio in ratios:
        ratio_str = _normalize_ratio_token(ratio)
        if ratio_str not in allowed_ratios:
            raise ValueError(f"Unsupported ratio '{ratio_str}'. Allowed: {allowed_ratios}")
        normalized_ratios.append(ratio_str)

    campaign_id = str(data.get("campaign_id", "campaign_mvp")).strip() or "campaign_mvp"

    return CampaignBrief(
        campaign_id=campaign_id,
        region=str(data["region"]).strip(),
        audience=str(data["audience"]).strip(),
        message=str(data["message"]).strip(),
        products=products,
        ratios=normalized_ratios,
    )


def _normalize_ratio_token(value: Any) -> str:
    """Normalizes ratio values, including YAML sexagesimal-coerced numbers."""

    text_value = str(value).strip()
    if ":" in text_value:
        return text_value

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

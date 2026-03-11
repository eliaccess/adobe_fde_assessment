from __future__ import annotations

import argparse
import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import dropbox
from dotenv import load_dotenv

from .brief_io import CampaignBrief, Product, load_brief
from .checks import LegalCheckResult, check_message_legal
from .config import load_app_config
from .dropbox_client import DropboxStorage
from .fal_provider import FalImageGenerator
from .image_ops import render_final_image

logger = logging.getLogger(__name__)


@dataclass
class AssetResult:
    """Represents one final creative generated or reused by the pipeline."""

    product_sku: str
    product_name: str
    ratio: str
    source: str
    local_output_path: str | None
    dropbox_output_path: str | None
    legal_flag: bool
    legal_terms: list[str]
    error_message: str | None = None


@dataclass
class PipelineOptions:
    """Input options for launching one pipeline run programmatically."""

    config: str = "config.yaml"
    brief: str = "inputs/brief.yaml"
    assets: str = "inputs/assets"
    out: str = "outputs"
    model: str | None = None
    use_dropbox: bool = False
    dbx_assets_root: str | None = None
    dbx_out_root: str | None = None
    fal_timeout: int | None = None
    fal_retries: int | None = None
    legal_model: str | None = None
    log_level: str = "INFO"


async def run_workflow(options: PipelineOptions) -> dict[str, Any]:
    """Runs the full creative workflow and returns a compact execution summary."""

    load_dotenv()
    _setup_logging(options.log_level)

    _configure_provider_environment()
    logger.info("Pipeline started")

    app_config = load_app_config(options.config)

    brief = load_brief(
        options.brief,
        default_ratios=app_config.default_ratios,
        allowed_ratios=app_config.allowed_aspect_ratios,
    )
    logger.info("Loaded brief '%s' with %d products", brief.campaign_id, len(brief.products))

    # The campaign message is shared across all outputs, so validate legal once per run.
    legal_result = check_message_legal(
        text=brief.message,
        prohibited_words=app_config.prohibited_words,
        model=options.legal_model or app_config.legal_model,
    )
    logger.info(
        "Legal check completed: source=%s is_legal=%s matched_terms=%s",
        legal_result.source,
        legal_result.is_legal,
        legal_result.matched_terms,
    )

    model_id = options.model or os.getenv("FAL_MODEL") or app_config.fal_model
    logger.info("Using Fal model: %s", model_id)
    fal_generator = FalImageGenerator(
        model_id=model_id,
        timeout_seconds=options.fal_timeout or app_config.fal_timeout,
        max_retries=options.fal_retries if options.fal_retries is not None else app_config.fal_retries,
    )

    dbx_assets_root = options.dbx_assets_root or app_config.dbx_assets_root
    dbx_out_root = options.dbx_out_root or app_config.dbx_out_root

    dropbox_storage = None
    if options.use_dropbox:
        token = _resolve_env_value("DROPBOX_API_KEY", "DROPBOX_ACCESS_TOKEN")
        try:
            dropbox_storage = DropboxStorage(token)
            dropbox_storage.validate_token()
            logger.info("Dropbox mode enabled")
        except (ValueError, dropbox.exceptions.AuthError) as error:
            logger.error("Dropbox disabled: %s", error)
            logger.error("Falling back to local-only mode for this run")
            dropbox_storage = None

    run_id = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    run_output_root = Path(options.out) / run_id
    run_output_root.mkdir(parents=True, exist_ok=True)
    logger.info("Local output root: %s", run_output_root)

    results: list[AssetResult] = []

    for product in brief.products:
        logger.info("Processing product '%s' (%s)", product.name, product.sku)
        for ratio in brief.ratios:
            logger.info("Processing ratio %s", ratio)
            try:
                result = await _process_product_ratio(
                    brief=brief,
                    product=product,
                    ratio=ratio,
                    assets_dir=Path(options.assets),
                    run_output_root=run_output_root,
                    fal_generator=fal_generator,
                    dropbox_storage=dropbox_storage,
                    dbx_assets_root=dbx_assets_root,
                    dbx_out_root=dbx_out_root,
                    legal_result=legal_result,
                    ratio_dimensions=app_config.ratio_dimensions,
                )
            except Exception as error:
                # Keep the run alive for remaining assets and report failures explicitly.
                logger.error(
                    "Asset failed after retries: product=%s ratio=%s error=%s",
                    product.sku,
                    ratio,
                    error,
                )
                result = AssetResult(
                    product_sku=product.sku,
                    product_name=product.name,
                    ratio=ratio,
                    source="failed",
                    local_output_path=None,
                    dropbox_output_path=None,
                    legal_flag=False,
                    legal_terms=[],
                    error_message=str(error),
                )
            results.append(result)
            logger.info("Completed asset: product=%s ratio=%s source=%s", product.sku, ratio, result.source)

    report = _build_report(brief=brief, run_id=run_id, results=results)
    report_path = run_output_root / "report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if dropbox_storage:
        try:
            dropbox_storage.upload_file(
                f"{dbx_out_root}/{run_id}/report.json",
                report_path.read_bytes(),
            )
        except dropbox.exceptions.AuthError as error:
            logger.error("Skipping Dropbox report upload due to auth error: %s", error)

    logger.info("Run complete. Output folder: %s", run_output_root)
    logger.info("Generated/Reused assets: %d", len(results))

    return {
        "run_id": run_id,
        "output_dir": str(run_output_root),
        "report_path": str(report_path),
        "report": report,
    }


async def main() -> None:
    """Runs the creative automation pipeline from CLI inputs."""

    args = _parse_args()
    options = PipelineOptions(
        config=args.config,
        brief=args.brief,
        assets=args.assets,
        out=args.out,
        model=args.model,
        use_dropbox=args.use_dropbox,
        dbx_assets_root=args.dbx_assets_root,
        dbx_out_root=args.dbx_out_root,
        fal_timeout=args.fal_timeout,
        fal_retries=args.fal_retries,
        legal_model=args.legal_model,
        log_level=args.log_level,
    )
    await run_workflow(options)


async def _process_product_ratio(
    brief: CampaignBrief,
    product: Product,
    ratio: str,
    assets_dir: Path,
    run_output_root: Path,
    fal_generator: FalImageGenerator,
    dropbox_storage: DropboxStorage | None,
    dbx_assets_root: str,
    dbx_out_root: str,
    legal_result: LegalCheckResult,
    ratio_dimensions: dict[str, tuple[int, int]],
) -> AssetResult:
    """Processes one product-ratio pair using reuse-first then generation fallback."""

    image_bytes, source = await _resolve_source_image(
        brief=brief,
        product=product,
        ratio=ratio,
        assets_dir=assets_dir,
        fal_generator=fal_generator,
        dropbox_storage=dropbox_storage,
        dbx_assets_root=dbx_assets_root,
    )

    final_image = render_final_image(
        image_bytes=image_bytes,
        message=brief.message,
        ratio=ratio,
        ratio_dimensions=ratio_dimensions,
    )
    logger.debug("Rendered final image for product=%s ratio=%s", product.sku, ratio)

    ratio_folder = ratio.replace(":", "x")
    local_path = run_output_root / product.sku / ratio_folder / "final.png"
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(final_image)

    dropbox_path = None
    if dropbox_storage:
        dropbox_path = f"{dbx_out_root}/{run_output_root.name}/{product.sku}/{ratio_folder}/final.png"
        try:
            dropbox_storage.upload_file(dropbox_path, final_image)
        except dropbox.exceptions.AuthError as error:
            logger.error("Dropbox upload failed for %s: %s", dropbox_path, error)
            dropbox_path = None

    return AssetResult(
        product_sku=product.sku,
        product_name=product.name,
        ratio=ratio,
        source=source,
        local_output_path=str(local_path),
        dropbox_output_path=dropbox_path,
        legal_flag=not legal_result.is_legal,
        legal_terms=legal_result.matched_terms,
    )


async def _resolve_source_image(
    brief: CampaignBrief,
    product: Product,
    ratio: str,
    assets_dir: Path,
    fal_generator: FalImageGenerator,
    dropbox_storage: DropboxStorage | None,
    dbx_assets_root: str,
) -> tuple[bytes, str]:
    """Resolves source image bytes from local/Dropbox assets, otherwise generates via Fal."""

    local_candidate = _first_local_asset(assets_dir / product.sku)
    if local_candidate:
        logger.info("Reusing local asset: %s", local_candidate)
        return local_candidate.read_bytes(), "reused-local"

    if dropbox_storage:
        try:
            dbx_candidates = dropbox_storage.list_product_assets(dbx_assets_root, product.sku)
            if dbx_candidates:
                logger.info("Reusing Dropbox asset: %s", dbx_candidates[0])
                return dropbox_storage.download_file(dbx_candidates[0]), "reused-dropbox"
        except dropbox.exceptions.AuthError as error:
            logger.error("Dropbox lookup failed, switching to generation for this asset: %s", error)

    prompt = _build_prompt(brief=brief, product=product, ratio=ratio)
    logger.info("Generating image via Fal for product=%s ratio=%s", product.sku, ratio)
    generated = await fal_generator.generate_image(prompt=prompt, aspect_ratio=ratio)
    return generated, "generated"


def _build_prompt(brief: CampaignBrief, product: Product, ratio: str) -> str:
    """Builds a concise generation prompt aligned with campaign context."""

    return (
        f"Create a social media ad visual for product '{product.name}' ({product.sku}). "
        f"Target audience: {brief.audience}. Market: {brief.region}. "
        f"Visual should support ratio {ratio}, high quality, modern look, and leave clean lower area for text overlay."
    )


def _first_local_asset(product_folder: Path) -> Path | None:
    """Returns first local image file for a product folder if present."""

    if not product_folder.exists():
        return None

    for candidate in sorted(product_folder.iterdir()):
        if candidate.is_file() and candidate.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            return candidate
    return None


def _build_report(brief: CampaignBrief, run_id: str, results: list[AssetResult]) -> dict[str, Any]:
    """Builds a compact machine-readable run report for evaluation."""

    reused = sum(1 for item in results if item.source.startswith("reused"))
    generated = sum(1 for item in results if item.source == "generated")
    failures = sum(1 for item in results if item.source == "failed")
    legal_flags = sum(1 for item in results if item.legal_flag)

    return {
        "run_id": run_id,
        "campaign_id": brief.campaign_id,
        "generated_at_utc": datetime.utcnow().isoformat() + "Z",
        "summary": {
            "products_count": len(brief.products),
            "ratios_count": len(brief.ratios),
            "total_assets": len(results),
            "assets_reused": reused,
            "assets_generated": generated,
            "assets_failed": failures,
            "legal_flags": legal_flags,
        },
        "assets": [asdict(item) for item in results],
    }


def _parse_args() -> argparse.Namespace:
    """Parses CLI arguments for local and optional Dropbox execution modes."""

    parser = argparse.ArgumentParser(description="Creative automation pipeline MVP")
    parser.add_argument("--config", default="config.yaml", help="Path to app config (.yaml/.yml/.json)")
    parser.add_argument("--brief", required=True, help="Path to campaign brief (.yaml/.yml/.json)")
    parser.add_argument("--assets", default="inputs/assets", help="Local input assets root")
    parser.add_argument("--out", default="outputs", help="Local output root")
    parser.add_argument("--model", default=None, help="Fal model id override")
    parser.add_argument("--use-dropbox", action="store_true", help="Enable Dropbox asset/source sync")
    parser.add_argument("--dbx-assets-root", default=None, help="Dropbox input assets root (overrides config)")
    parser.add_argument("--dbx-out-root", default=None, help="Dropbox output root (overrides config)")
    parser.add_argument("--fal-timeout", type=int, default=None, help="Fal generation timeout in seconds (overrides config)")
    parser.add_argument("--fal-retries", type=int, default=None, help="Fal generation retries after initial attempt (overrides config)")
    parser.add_argument("--legal-model", default=None, help="OpenAI model for binary legal check (overrides config)")
    parser.add_argument("--log-level", default=os.getenv("LOG_LEVEL", "INFO"), help="Logging level (DEBUG, INFO, WARNING, ERROR)")
    return parser.parse_args()


def _configure_provider_environment() -> None:
    """Normalizes provider env vars so SDK defaults work across naming conventions."""

    fal_value = _resolve_env_value("FAL_AI_API_KEY", "FAL_KEY")
    if fal_value:
        os.environ["FAL_KEY"] = fal_value


def _resolve_env_value(*names: str) -> str:
    """Returns the first non-empty environment value from candidate variable names."""

    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def _setup_logging(level_name: str) -> None:
    """Configures terminal logging once using the requested verbosity level."""

    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    # Reduce repetitive HTTP polling noise while keeping pipeline logs visible.
    logging.getLogger("httpx").setLevel(logging.WARNING)


if __name__ == "__main__":
    try:
        import asyncio

        asyncio.run(main())
    except Exception as e:
        logger.exception("Pipeline execution failed: %s", e)
        exit(1)

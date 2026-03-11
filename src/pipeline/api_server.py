from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .app import PipelineOptions, run_workflow

logger = logging.getLogger(__name__)

app = FastAPI(title="Creative Pipeline API", version="1.0.0")
_run_lock = asyncio.Lock()


class RunRequest(BaseModel):
    """Payload for triggering one workflow run."""

    config_text: str
    brief_text: str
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


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    """Serves a minimal UI to launch the workflow."""

    index_path = Path("web/index.html")
    if not index_path.exists():
        raise HTTPException(status_code=500, detail="UI file not found: web/index.html")
    return index_path.read_text(encoding="utf-8")


@app.post("/api/run")
async def run_pipeline(payload: RunRequest) -> dict:
    """Launches the workflow and returns the generated report payload."""

    if _run_lock.locked():
        raise HTTPException(status_code=409, detail="A workflow run is already in progress")

    request_id = uuid4().hex[:12]
    tmp_root = Path("tmp/api_inputs") / request_id
    tmp_root.mkdir(parents=True, exist_ok=True)

    config_path = tmp_root / "config.yaml"
    brief_path = tmp_root / "brief.yaml"
    config_path.write_text(payload.config_text, encoding="utf-8")
    brief_path.write_text(payload.brief_text, encoding="utf-8")

    options = PipelineOptions(
        config=str(config_path),
        brief=str(brief_path),
        assets=payload.assets,
        out=payload.out,
        model=payload.model,
        use_dropbox=payload.use_dropbox,
        dbx_assets_root=payload.dbx_assets_root,
        dbx_out_root=payload.dbx_out_root,
        fal_timeout=payload.fal_timeout,
        fal_retries=payload.fal_retries,
        legal_model=payload.legal_model,
        log_level=payload.log_level,
    )

    async with _run_lock:
        logger.info("API requested workflow run")
        try:
            result = await run_workflow(options)
        except Exception as error:
            logger.exception("Workflow run failed: %s", error)
            raise HTTPException(status_code=500, detail=str(error)) from error

    report_path = result.get("report_path")
    report_json = None
    if isinstance(report_path, str) and Path(report_path).exists():
        report_json = json.loads(Path(report_path).read_text(encoding="utf-8"))

    return {
        "status": "ok",
        "run_id": result.get("run_id"),
        "output_dir": result.get("output_dir"),
        "report_path": report_path,
        "report": report_json or result.get("report"),
    }


@app.post("/api/assets/upload")
async def upload_assets(
    product_sku: str = Form(...),
    assets_root: str = Form("inputs/assets"),
    files: list[UploadFile] = File(...),
) -> dict:
    """Uploads asset files into mock/local storage under assets_root/product_sku/."""

    safe_sku = product_sku.strip()
    if not safe_sku:
        raise HTTPException(status_code=400, detail="product_sku is required")

    target_dir = Path(assets_root) / safe_sku
    target_dir.mkdir(parents=True, exist_ok=True)

    saved_files: list[str] = []
    for upload in files:
        filename = Path(upload.filename or "").name
        if not filename:
            continue

        destination = target_dir / filename
        content = await upload.read()
        destination.write_bytes(content)
        saved_files.append(str(destination))

    if not saved_files:
        raise HTTPException(status_code=400, detail="No valid files were uploaded")

    return {
        "status": "ok",
        "assets_root": str(Path(assets_root)),
        "product_sku": safe_sku,
        "saved_count": len(saved_files),
        "saved_files": saved_files,
    }

# Creative Automation Pipeline (MVP)

Local proof-of-concept to automate social ad creatives with:
- reuse-first asset logic
- Fal.AI image generation fallback
- message overlay on final images
- legal check + run reporting
- CLI and API/UI execution paths

## Project Layout

Core code is in `src/pipeline`.

Root launchers are kept for convenience:
- `python app.py ...`
- `uvicorn api_server:app --reload --port 8000`

## Prerequisites

- Python 3.11+
- Valid Fal API key
- OpenAI API key (for model-based legal check)
- Dropbox token only if Dropbox mode is used

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Environment Variables

Set these in `.env` or your shell:

```dotenv
FAL_AI_API_KEY=your_fal_key
OPENAI_API_KEY=your_openai_key

# Optional
FAL_MODEL=fal-ai/nano-banana-2
DROPBOX_API_KEY=your_dropbox_token
LOG_LEVEL=INFO
```

Compatibility aliases supported by the app:
- Fal key: `FAL_AI_API_KEY` (preferred), `FAL_KEY`
- Dropbox token: `DROPBOX_API_KEY` (preferred), `DROPBOX_ACCESS_TOKEN`

## Inputs

- Campaign brief: `inputs/brief.yaml` (campaign content)
- Config: `config.yaml` (constants and defaults)
- Local assets: `inputs/assets/<product_sku>/*`

Important YAML note:
- Keep aspect-ratio values quoted in YAML (example: `"16:9"`).

## Run via CLI

Minimal local run:

```bash
python app.py \
  --config config.yaml \
  --brief inputs/brief.yaml \
  --assets inputs/assets \
  --out outputs
```

With Dropbox enabled:

```bash
python app.py \
  --config config.yaml \
  --brief inputs/brief.yaml \
  --assets inputs/assets \
  --out outputs \
  --use-dropbox \
  --dbx-assets-root /inputs/assets \
  --dbx-out-root /outputs
```

Useful runtime options:
- `--fal-timeout` (seconds)
- `--fal-retries`
- `--legal-model`
- `--model` (Fal model override)

## Run via API + UI

Start server:

```bash
uvicorn api_server:app --reload --port 8000
```

Open:

```text
http://127.0.0.1:8000
```

UI features:
- Edit Brief YAML directly
- Upload assets to mock/local storage by product SKU
- Advanced options under closed `Parameters` section

## API Endpoints

### 1) Launch Workflow

`POST /api/run`

Body fields:
- `brief_text` (YAML string)
- `config_text` (YAML string)
- `assets` (path)
- `out` (path)
- optional runtime overrides (`model`, `fal_timeout`, `fal_retries`, `legal_model`, `use_dropbox`, ...)

### 2) Upload Assets (Mock Storage)

`POST /api/assets/upload`

Multipart form fields:
- `product_sku`
- `assets_root` (default `inputs/assets`)
- `files` (one or more image files)

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/assets/upload \
  -F "product_sku=shoe_runner_x" \
  -F "assets_root=inputs/assets" \
  -F "files=@/absolute/path/to/asset1.png"
```

## Output

Each run creates a timestamped folder:

```text
outputs/
  <run_id>/
    <product_sku>/
      1x1/final.png
      9x16/final.png
      16x9/final.png
    report.json
```

`report.json` includes summary counts (`reused`, `generated`, `failed`, legal flags) and per-asset details.

## Behavior Summary

For each product and ratio:
1. Try local asset reuse
2. If Dropbox mode enabled, try Dropbox reuse
3. If missing, generate with Fal
4. Compose final image with message overlay
5. Record legal/report metadata

## Troubleshooting

- Fal overload errors: increase `--fal-retries` and/or `--fal-timeout`.
- Dropbox auth errors: refresh token or run without `--use-dropbox`.
- Ratio validation errors: ensure ratio values are quoted in YAML (for example `"1:1"`).

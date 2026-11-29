# InterviewReady

AI-powered, privacy-first interview preparation platform. Local AI by default (Ollama).

- Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · Decisions: [docs/adr/](docs/adr/)
- Status: [PROJECT_STATUS.md](PROJECT_STATUS.md)

## Prerequisites (macOS, all free)

| Tool | Version | Notes |
|---|---|---|
| PostgreSQL | 16+ (18 recommended) | Postgres.app works; `uuidv7()` needs 18 |
| Ollama | recent | must run natively (Metal GPU) |
| uv | 0.12+ | installs Python 3.13 automatically |
| Node.js | 24 | npm included |

## First-time setup

```bash
cp .env.example .env                     # optional: defaults work locally
createdb interviewready && createdb interviewready_test
ollama pull qwen3:8b                     # default model (~5 GB)
ollama pull qwen2.5vl:7b                 # vision: image questions + scanned-PDF OCR (~6 GB, M8)

cd apps/api && uv sync && uv run alembic upgrade heads   # note: "heads" (app + procrastinate)
cd ../web && npm install                         # also copies voice-detection assets to public/vad

# Voice models (M7, optional; ~1.7 GB, free):
mkdir -p ../../models/kokoro && cd ../../models/kokoro
curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx
curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
cd ../../apps/api && uv run python -c "from huggingface_hub import snapshot_download as d; d('mlx-community/whisper-large-v3-turbo')"
```

## Run (three terminals)

> `--timeout-graceful-shutdown` matters: progress/chat use long-lived streams (SSE); without a
> timeout a reload or restart waits for them forever. Clients reconnect or fall back to polling.

```bash
cd apps/api && uv run uvicorn app.main:app --reload --reload-dir app --port 8000 --timeout-graceful-shutdown 3
                                                           # API  → http://localhost:8000/api/docs
cd apps/api && uv run python -m app.worker                  # background jobs (AI tasks)
cd apps/web && npm run dev                                  # web  → http://localhost:3100
```

Open http://localhost:3100, create an account, then go to **Resume** and upload a PDF/DOCX
(a fictional sample is in `apps/web/e2e/fixtures/sample-resume.docx`). Analysis takes 1–3 minutes
on a local model. Then **Prep kit → Generate my kit** (~5 minutes), edit it and approve it.
**Settings → AI engine → Run AI check** verifies the model round trip.

## Quality checks

```bash
cd apps/api && uv run pytest && uv run ruff check . && uv run mypy app
cd apps/web && npm test && npm run lint && npm run typecheck && npm run build
cd apps/web && npm run gen:api        # regenerate TS types after backend schema changes (API must run)
cd apps/web && npm run e2e            # browser tests vs the REAL stack (API + worker running; ~2-3 min)
                                      # first time only: npx playwright install chromium
cd apps/api && uv run python ../../evals/bakeoff.py qwen3:8b gemma3:12b   # local model smoke benchmark
```

## Switching the LLM

Business code requests a *purpose* (e.g. `resume_extraction`), never a model.
- Different Ollama model: set `LLM_MODEL=gemma3:12b` in `.env` and restart the API + worker.
- Different provider (future): add an adapter in `apps/api/app/ai/providers/`, register its
  `kind` in `apps/api/app/ai/registry.py`, add a block to `config/ai.yaml`. No business-logic changes.

## Optional: image generation (off by default)

Topic illustrations use a separately running [ComfyUI](https://github.com/comfyanonymous/ComfyUI)
(GPL-3, driven over HTTP only) with SDXL base 1.0 (~7 GB, CreativeML OpenRAIL++-M). Install
it yourself, start it on port 8188 with `sd_xl_base_1.0.safetensors` in its checkpoints folder,
then set `IMAGE_PROVIDER=comfyui` in `.env` and restart the API + worker. Local LLMs are unloaded
before each image job so both fit in 16 GB. Diagrams don't need this: the mentor draws Mermaid.

## Database migrations

```bash
cd apps/api
uv run alembic revision --autogenerate -m "describe change" --head app@head
uv run alembic upgrade heads
```

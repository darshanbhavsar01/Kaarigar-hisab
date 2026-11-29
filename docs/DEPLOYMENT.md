# Deployment on GCP (low cost)

Target: near-zero monthly cost at demo scale, while staying reliable during judging.

## Services used
| Need | Service | Cost control |
| --- | --- | --- |
| App hosting | **Cloud Run** (one service, request-based billing) | min-instances 0 normally; set 1 only during live judging windows, then back to 0 |
| Container images | **Artifact Registry** (asia-south1) | Cleanup policy: keep last 3 images |
| Build | Cloud Build from source (`gcloud run deploy --source .`) | Free daily build minutes cover this |
| LLM | **Two Gemini API keys** (Google AI Studio) on Flash models, **Groq** as last fallback | Free tiers; failover on quota (see ARCHITECTURE.md); temperature 0; short prompts |
| TTS | **Gemini TTS** on the AI Studio keys now; **Cloud Text-to-Speech** (gu-IN, hi-IN) once billing is on (`CLOUD_TTS_ENABLED=true`) | WAV cached by text hash in memory + `/tmp/tts_cache`; generated on first play, not at startup, to save free-tier quota |
| Secrets | Cloud Run env vars from **Secret Manager** | One secret per key |
| Database | SQLite inside the container | See persistence below |
| Budget | **Billing budget alert** at a small amount (e.g. ₹500) | Email alerts at 50/90/100% |

Do NOT use: Cloud SQL, GKE, load balancers, Memorystore, or always-on VMs.

## Cloud Run settings
Deploy from a clean export of the last commit, so uncommitted or local-only files are
never uploaded to Cloud Build:
```
rm -rf /tmp/kh-deploy && mkdir /tmp/kh-deploy && git archive HEAD | tar -x -C /tmp/kh-deploy
gcloud run deploy kaarigar-hisaab \
  --source /tmp/kh-deploy --region asia-south1 \
  --memory 512Mi --cpu 1 --concurrency 40 \
  --min-instances 0 --max-instances 1 \
  --allow-unauthenticated \
  --set-secrets GEMINI_API_KEY_PRIMARY=gemini-key-primary:latest,GEMINI_API_KEY_SECONDARY=gemini-key-secondary:latest,GROQ_API_KEY=groq-key:latest,SECRET_KEY=app-secret-key:latest
```
- `--max-instances 1` keeps one SQLite file consistent and caps cost.
- Health check route: `GET /healthz`.
- Before a judging slot: `gcloud run services update kaarigar-hisaab --min-instances 1`
  (no cold start); afterwards set it back to 0.

## Persistence (SQLite on Cloud Run)
The container filesystem resets on restart.
- **Round 2 (default):** seed demo data on startup; demo-made entries live until restart.
  Acceptable for judging.
- **If persistence is needed:** add Litestream to replicate SQLite to a GCS bucket
  (pennies per month) and restore on startup. Never put the live SQLite file on a GCS
  FUSE mount (unsafe for writes).

## Dockerfile essentials
- `python:3.12-slim`, non-root user, `COPY` only `app/` and `pyproject.toml` (never the repo root), `pip install --no-cache-dir`, copy built CSS,
  `CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}`.
- `.dockerignore`: `.git`, `tests`, `.venv`, `docs`, plus everything in `.gitignore`.
- `.gcloudignore`: first line `#!include:.gitignore`, so local-only files never upload.

## Day-one checklist
1. Create project, enable Cloud Run, Artifact Registry, Cloud Build, Secret Manager,
   Text-to-Speech APIs; set the budget alert.
2. Store both Gemini keys, the Groq key and a random `SECRET_KEY` in Secret Manager.
3. Deploy a hello-world `/healthz` in the first hour.
4. Redeploy after each working phase; keep the public URL in the README.

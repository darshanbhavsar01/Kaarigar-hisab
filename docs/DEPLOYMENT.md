# Deployment on GCP (low cost)

Target: near-zero monthly cost at demo scale, while staying reliable during judging.

## Services used
| Need | Service | Cost control |
| --- | --- | --- |
| App hosting | **Cloud Run** (one service, request-based billing) | min-instances 0 normally; set 1 only during live judging windows, then back to 0 |
| Container images | **Artifact Registry** (asia-south1) | Cleanup policy: keep last 3 images |
| Build | Cloud Build from source (`gcloud run deploy --source .`) | Free daily build minutes cover this |
| LLM | **Vertex AI Gemini** first (when `GCP_PROJECT` is set), then **two Gemini API keys** (Google AI Studio) on Flash models, **Groq** as last fallback | Free tiers; failover on quota (see ARCHITECTURE.md); temperature 0; short prompts |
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
- Health check route: `GET /health`. (Cloud Run's front end reserves `/healthz` on
  `run.app` URLs and answers it with its own 404; `/healthz` only works locally.)
- Before a judging slot: `gcloud run services update kaarigar-hisaab --min-instances 1`
  (no cold start); afterwards set it back to 0.

## Current deployment
- Project `project-5b6df6e5-bc60-4c13-96c` (free trial billing), region `asia-south1`.
- URL: https://kaarigar-hisaab-481725276131.asia-south1.run.app
- APIs: Cloud Run, Artifact Registry, Cloud Build, Secret Manager, Text-to-Speech,
  Billing Budgets (+ Cloud Storage, already on). Budget alert: 500 INR at 50/90/100%.
- Secrets: `gemini-key-primary`, `gemini-key-secondary`, `groq-key`, `app-secret-key`,
  `organiser-code`. Runtime service account `481725276131-compute@` has
  `secretmanager.secretAccessor` on each, `run.builder` on the project (for source
  builds) and `storage.objectAdmin` on the Litestream bucket.
- Env: `CLOUD_TTS_ENABLED=true` (Cloud TTS first, Gemini TTS fallback),
  `LITESTREAM_BUCKET=kaarigar-hisaab-db-481725276131`.

Redeploy:
```
rm -rf /tmp/kh-deploy && mkdir /tmp/kh-deploy && git archive HEAD | tar -x -C /tmp/kh-deploy
gcloud run deploy kaarigar-hisaab --project project-5b6df6e5-bc60-4c13-96c \
  --source /tmp/kh-deploy --region asia-south1 \
  --memory 512Mi --cpu 1 --concurrency 40 --min-instances 0 --max-instances 1 \
  --no-cpu-throttling --allow-unauthenticated \
  --set-secrets GEMINI_API_KEY_PRIMARY=gemini-key-primary:latest,GEMINI_API_KEY_SECONDARY=gemini-key-secondary:latest,GROQ_API_KEY=groq-key:latest,SECRET_KEY=app-secret-key:latest,ORGANISER_CODE=organiser-code:latest \
  --set-env-vars CLOUD_TTS_ENABLED=true,LITESTREAM_BUCKET=kaarigar-hisaab-db-481725276131
```

## Vertex AI (Phase 9)
Vertex AI Gemini is tried before the AI Studio keys (much higher quota, billed to the GCP
credits, no key). One-time setup, then add the env vars to the redeploy:
```
gcloud services enable aiplatform.googleapis.com --project project-5b6df6e5-bc60-4c13-96c
gcloud projects add-iam-policy-binding project-5b6df6e5-bc60-4c13-96c   --member serviceAccount:481725276131-compute@developer.gserviceaccount.com   --role roles/aiplatform.user
# add to the redeploy command:
#   --set-env-vars ...,GCP_PROJECT=project-5b6df6e5-bc60-4c13-96c,VERTEX_LOCATION=global,IN_APP_MIC=false
```
- Check after deploy: the logs show `stt by stt-vertex:...` / no `vertex:` failover
  warnings; then remove the AI Studio secrets once and confirm voice still works.
- `IN_APP_MIC=false` for the demo and video (Wispr Flow is the only dictation path shown);
  `true` for pilots on phones without Wispr Flow.
- Keep the budget alert; Vertex calls are billed per token.

## Persistence (SQLite on Cloud Run)
The container filesystem resets on restart.
- **Round 2 (default):** seed demo data on startup; demo-made entries live until restart.
  Acceptable for judging.
- **Now (Phase 7):** Litestream replicates SQLite to the GCS bucket named in
  `LITESTREAM_BUCKET` and restores it on startup (`deploy/run.sh`). Never put the live
  SQLite file on a GCS FUSE mount (unsafe for writes). Litestream needs CPU between
  requests, so the service runs with `--no-cpu-throttling` (billed while an instance is
  up; it still scales to zero when idle).

## Dockerfile essentials
- `python:3.12-slim`, non-root user, Litestream `.deb` picked by `TARGETARCH` (amd64 or
  arm64), `COPY` only `app/`, `deploy/` and
  `pyproject.toml` (never the repo root); built CSS is committed.
- `CMD /srv/deploy/run.sh` (uvicorn with `--proxy-headers`, wrapped by Litestream when
  the bucket is set).
- `.dockerignore`: `.git`, `tests`, `.venv`, `docs`, plus everything in `.gitignore`.
- `.gcloudignore`: first line `#!include:.gitignore`, so local-only files never upload.

## Day-one checklist
1. Create project, enable Cloud Run, Artifact Registry, Cloud Build, Secret Manager,
   Text-to-Speech APIs; set the budget alert.
2. Store both Gemini keys, the Groq key and a random `SECRET_KEY` in Secret Manager.
3. Deploy a hello-world `/health` in the first hour.
4. Redeploy after each working phase; keep the public URL in the README.

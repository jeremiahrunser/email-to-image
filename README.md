# Email → Image (hosted web app)

FastAPI backend that wraps the Python rendering script, plus a single-page frontend. Upload an `.eml`, get back a high-quality PNG, JPG, or animated GIF.

## What's in here

```
web_app/
├── main.py            FastAPI app: /api/convert + serves the frontend
├── render_core.py     Shared rendering logic (parse .eml, drive Playwright)
├── requirements.txt
├── static/
│   └── index.html     Frontend (upload + form)
├── Dockerfile         Built on Playwright's official Python image
├── render.yaml        One-click deploy to Render.com
└── fly.toml           Fly.io config
```

## Run it locally

```bash
cd web_app
pip install -r requirements.txt
playwright install chromium
uvicorn main:app --reload
```

Open `http://127.0.0.1:8000`.

## Auth (recommended for any public deploy)

Set the `APP_TOKEN` environment variable on the server. The frontend will show a token field and store the value in `localStorage`. Requests without a matching `X-App-Token` header get a 401.

```bash
APP_TOKEN="your-long-random-string" uvicorn main:app
```

Without `APP_TOKEN` set, the endpoint is **public**. Anyone who finds the URL can use it. Fine for `localhost`. Not fine for a public domain.

## Deploy

### Render (easiest, has free tier)

1. Push this folder to a GitHub repo.
2. In Render: **New → Blueprint** and pick the repo. It reads `render.yaml`.
3. In the service's **Environment** tab, set `APP_TOKEN` to a random string.
4. Done. URL will look like `https://email-to-image.onrender.com`.

Free tier spins the service down after 15 minutes of inactivity. First request after a spin-down takes ~30 seconds. For "just me" personal use, that's usually fine. Upgrade to the $7/mo starter plan to keep it warm.

### Fly.io (more control, generous free tier)

```bash
# One-time
brew install flyctl                  # or curl -L https://fly.io/install.sh | sh
fly auth login
cd web_app
fly launch --no-deploy               # edit the suggested app name in fly.toml
fly secrets set APP_TOKEN="your-long-random-string"
fly deploy
```

URL will be `https://<your-app-name>.fly.dev`.

### Anywhere else with Docker

```bash
docker build -t email-to-image .
docker run -p 8000:8000 -e APP_TOKEN="your-secret" email-to-image
```

Any container host works (Railway, DigitalOcean App Platform, AWS Fargate, your own VPS). The Dockerfile is the only deployment-specific thing.

## API

```
POST /api/convert
Headers:  X-App-Token: <token>     (only if APP_TOKEN is set)
Body:     multipart/form-data
  file          (required)  .eml file
  format        png | jpg | gif    default: png
  width         200-2000  default: 600
  scale         1 | 2 | 3  default: 2 (static only; GIF always uses 1)
  quality       40-100  default: 90 (JPG only)
  gif_duration  0.5-30  default: 5  (seconds)
  gif_fps       2-20    default: 10
Returns:  binary image, Content-Type matches format
```

## Iterating from here with Claude Code

This is a reasonable point to hand off to [Claude Code](https://docs.claude.com/en/docs/claude-code/overview):

```bash
npm install -g @anthropic-ai/claude-code
cd web_app
claude
```

Concrete things Claude Code is good for next:
- Add a thumbnail cache so re-rendering the same email is instant
- Add a "history" view showing the last N conversions
- Add a queue + worker for batch uploads
- Convert the single-page frontend to React + shadcn/ui
- Add Sentry or a logging integration
- Wire up a custom domain

## Tested

The app was sanity-checked end-to-end before shipping:
- Health endpoint returns 200
- Config endpoint correctly reports `auth_required`
- POST `/api/convert` with PNG returns a 1200×1600 retina image
- POST `/api/convert` with GIF returns a true animated GIF
- Auth path: 401 without token, 200 with correct token
- Frontend HTML serves at `/`

## What this still doesn't handle

- `.msg` (Outlook native) files
- Live email pulled from Gmail/Outlook accounts (would need OAuth)
- Email-client-specific previews (Outlook MSO, Apple Mail, etc.) — for that you still want Litmus or Email on Acid
- Concurrent requests at scale (the browser instance is shared across requests; for >1 simultaneous user, you'd want a browser pool)

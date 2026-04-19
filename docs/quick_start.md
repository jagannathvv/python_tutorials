# Quick start — run a pipeline in 5 minutes

This is the fastest way to see GovStudio work on your laptop. No Databricks or Snowflake
account is needed — we'll use the built-in **local demo engine**.

## 1. Install

```bash
git clone <this-repo>
cd python_tutorials
pip install -e ".[dev]"
```

## 2. Start the web app

```bash
uvicorn webapp.main:app --reload --port 8080
```

The first time it starts, the app seeds an **admin user** and a **demo connection** so you
do not see a blank screen.

## 3. Sign in

Open http://localhost:8080 and sign in with:

- **Email:** `admin@example.gov`
- **Password:** `ChangeMeOnFirstLogin!`

Change this password immediately from *Users*.

## 4. Build your first pipeline

1. Click **+ New pipeline**.
2. Step 1 — **Basics**: give it a name (for example `my-first-pipeline`), pick
   `local-demo` as the platform, click *Next*.
3. Step 2 — **Steps**: click **Bring in data**, then click **See what's in the data**,
   then click **Check data quality**. You now have three blocks stacked in order.
4. Step 3 — **Finish**: click **Save pipeline**.

## 5. Run it

On the pipeline page click **▶ Run now**. You'll land on the run page and watch each block
turn green as it finishes. The whole thing takes a few seconds on the local engine.

## 6. Schedule it (optional)

On the pipeline page there's a **Schedule** card. Enter a cron expression
(`*/15 * * * *` for every 15 minutes) and press **Save schedule**. The in-process
scheduler will pick it up and enqueue runs on time.

---

## Running with Docker Compose (Postgres)

For a more realistic setup that uses Postgres and separates the web, scheduler, and
workers:

```bash
cp .env.example .env
docker compose up --build
```

Then open http://localhost:8080.

## What's next

- Add a **real connection** — *Connections* → *+ New connection* → pick Databricks or
  Snowflake and enter the URL + vault paths.
- Build a **rule template** in the *Rule library* so teams reuse the same checks across
  pipelines.
- Read the full **[user guide](web_app_guide.md)** for what every block does.

# GovStudio — User guide

This guide is written for anyone who uses the web app. You do **not** need to be a data
engineer. If you can build a list on a phone, you can build a pipeline here.

## Vocabulary (you only need these five)

| Word | What it means |
| --- | --- |
| **Connection** | How we reach your data. A warehouse (Databricks, Snowflake), a database, or a file location. |
| **Pipeline** | A recipe: a list of steps we run in order. |
| **Block / Step** | One thing in the recipe. "Bring in data" is a block. "Check data quality" is a block. |
| **Run** | What happens when the pipeline is executed. Every run gets a status — success, warning, failure. |
| **Schedule** | A clock: "run this pipeline every morning at 6." |

## The blocks you can use

You pick these in step 2 of the pipeline builder.

| Block | Use it when… |
| --- | --- |
| 🔌 **Bring in data** | You want to copy data from a file, database, or API into your warehouse. |
| 🔍 **See what's in the data** | You want a profile: row counts, missing values, most common values. |
| ✅ **Check data quality** | You want rules like "no empty IDs" or "dates aren't in the future." |
| 📝 **Check against a contract** | Your downstream team promised you specific columns and types. This verifies that. |
| 🛡️ **Find personal info** | You need to know which columns look like SSN, email, phone, etc. |
| 🎭 **Hide personal info** | You need to mask or tokenize sensitive columns. |
| 🔐 **Set who can see what** | You want role-based access on the table. |
| 🏷️ **Label and document** | You want to add owner, description, and classification so the catalog is useful. |
| 👀 **Watch for problems** | You want alerts if the table is late, too small, or its shape changed. |
| 📚 **Build history (SCD)** | You want a dimension that keeps historical versions of each row. |
| ⭐ **Build a lookup table** | You want a clean dimension with a surrogate key. |
| 🎯 **Build a fact table** | You want measures joined to dimensions in a star schema. |

## Five-minute tour

1. **Sign in.** Use the temporary password your admin gave you. Change it right away.
2. **Home page.** Big tiles tell you how many pipelines, connections, and runs you have
   today. The "Recent runs" table shows the last 10 executions.
3. **Connections.** This is where you tell the app how to reach your data. Click
   **+ New connection**, pick the type, fill in the obvious fields, save.
   - Tip: for passwords and tokens, enter the **vault path** (e.g.
     `vault:prod/snowflake/token`). We never store the raw secret in the app.
4. **Pipelines.** Build your recipe: name it, pick blocks, save. Press **Run now** to try
   it immediately. Add a schedule if you want it to run automatically.
5. **Runs.** Every run is recorded with its status, who triggered it, and how long it
   took. Click a run to see each block live and read its logs.
6. **Rule library.** Save reusable bundles of quality checks — e.g. "PII baseline" — and
   reuse them in any pipeline by importing the rules into a Check data quality block.
7. **Users** (admin only). Add teammates with the right role.

## Roles — who can do what

| Role | Pipelines | Runs | Connections | Rule library | Users |
| --- | --- | --- | --- | --- | --- |
| **Analyst** | view | view | view | view | — |
| **Steward** | view | run | view | create & edit | — |
| **Engineer** | create & edit | run | create & edit | create & edit | — |
| **Admin** | all | all | all | all | manage |

## Statuses — what the coloured pill means

- **Queued** — waiting for a worker.
- **Running** — actively executing.
- **Success** — everything passed.
- **Warning** — some rules were flagged but the pipeline kept going.
- **Failure** — a block failed and the pipeline stopped.
- **Canceled** — someone or something stopped the run before it finished.

## Frequently asked

**Q: I don't see my data source in the dropdown.**
A: You haven't added a connection yet. Go to *Connections* → *+ New connection*.

**Q: I'm not sure what's wrong with my pipeline.**
A: Open the run, click a red or amber step, and expand **Logs**. The last few lines almost
always contain the reason.

**Q: Why don't I see the passwords I entered?**
A: By design. The app only stores the **vault path** (a pointer). Real secrets live in
your vault (Key Vault / Secrets Manager / Databricks Secrets).

**Q: How do I pause a pipeline without deleting it?**
A: Edit the schedule and uncheck *Enabled*. History is preserved.

**Q: Where is the data actually processed?**
A: On the platform you chose — Databricks, Snowflake, or the local demo. The web app
issues SQL or API calls. It never downloads your data.

## If something goes wrong

Ask your admin to check:

1. *Runs* → pick the failed run → read the **Logs** and **Issues** section.
2. *Users* → check that your account is **Active** and has the right role.
3. `docker compose logs web scheduler worker` (server-side).

For platform errors (Databricks job failed, Snowflake warehouse suspended), the logs will
point to the exact error code returned by the platform.

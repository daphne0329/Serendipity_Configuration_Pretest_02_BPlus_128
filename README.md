# Pretest 02 | B+ 128

This directory is the service root. The release includes the English stimuli, a PostgreSQL-backed allocator and a read-only dashboard. It contains no credentials, survey data or participant records. Keep the study materials in a private repository. Review [the survey integration](QUALTRICS.md) before any test with Qualtrics. The old URL change alone cannot enable balancing.

## Frozen material

Release `PT02_BPlus128_v1` uses `Pretest02.xlsx` and `manifest.json`. Normal has 8 European articles per preferred topic. The 12 ordered pairs of distinct topics each have 4 low and 4 high unexpectedness articles. The total is 32 + 48 + 48. The B+ set includes E564P and E282S and excludes E855S. The last four legacy similarity columns are intentionally empty. Scores from earlier versions of the texts do not populate this release.

Run `python verify.py` from this folder with Python 3.13 and openpyxl installed for an offline check of the catalog, field contract, list composition, ordering and allocator. This check needs no database. A mismatch in workbook bytes, unexpected sheet structure, missing or repeated content, incorrect article lengths or an incomplete pairing prevents service startup. Edit a copy for review. A revised release requires regenerated checksums, a reviewed mapping and a fresh run identifier.

## Configuration for a future test

Use the contents of this folder at repository root, including the templates directory. Keep the manifest and workbook byte-for-byte unchanged. The Dockerfile runs the material check during the build and launches Gunicorn on the platform PORT (fallback 8080). The included railway.json specifies a Dockerfile build and the readiness path. Use a new persistent PostgreSQL database for this experiment. The application creates its pt02_ tables, constraints and index on startup using schema.sql. The database user needs permission to do so. No external scheduler or mounted data directory is required. Do not reuse the calibration quota database.

| Variable | Required value |
|---|---|
| DATABASE_URL | Private PostgreSQL connection URI supplied to the service at runtime. |
| PT02_MODE | `test` by default. Use `live` only for a separately authorized run. |
| PT02_RUN | A stable run label matching [a-z0-9_-] with 1 to 48 characters, e.g. `pilot02_sandbox_01`. |
| PT02_ORIGINS | Exact HTTPS origins of the actual survey frames, comma separated. No paths, trailing slashes or wildcards. Verify the origin in both desktop and mobile previews. |
| PT02_API_KEY | Server credential used only by the survey web services and the workflow. |
| PT02_SIGNING_KEY | Private service-only key for pseudonymous IDs and display tokens. Keep stable for the run. |
| PT02_ADMIN_KEY | Separate password for the read-only dashboard user `review`. |

Use three distinct random keys. Each key must have 32 to 128 URL-safe alphanumeric, hyphen or underscore characters and at least ten distinct characters. Generate independently with a secure random generator. Keep values out of the repository, client code, query strings, screenshots and logs. Use separate credentials and endpoints for test and live. A run is isolated by mode and run label. Its database fingerprint binds the material manifest and signing key. Changing either in place blocks startup. Changing the label starts an empty namespace. Preserve the same label, signing key and database on restart.

For a local test with an isolated database, install requirements.txt in a virtual environment and use `python app.py` on loopback. Production uses the Dockerfile entry point. Check `GET /health` for HTTP 200, Status ready, the correct Mode, Deployment_ID, Pool_SHA256 matching the manifest, and counts 32, 48, 48. A failed database readiness check returns an error. Readiness does not validate survey routing.

## Allocation

Use the three authenticated `/session/` routes together as specified in [the integration plan](qualtrics_plan.json). For a stable study SESSION_ID the first group and first confirmed order persist across fresh response IDs. The server stores only a run-specific keyed digest of the session identifier. A fresh response may repeat reading pages, but each article position counts only once. The service cannot restore survey answers or the browser's page. Missing session IDs are rejected in live session mode. Retain the original routes only for response-based clients. Do not mix the two paths within one study session.

1. Precheck validates the profile and returns 12 provisional candidates. No articles are held or counted.
2. After Qualtrics selects the group, reserve creates one fixed assignment. For LowP the list uses four regular and two cross-topic articles. For HighP it uses two regular and four cross-topic articles. The cross-topic articles all belong to the assigned U level. Only six slots enter the balancing calculation.
3. For each category, load is confirmed displays plus unexpired unseen reservations. Minimize total load within the profile, U level and proportion first. Break ties by the shared pool for the preferred topic, then the specific reading context, then the fewest broken pairs. Randomize remaining ties and shuffle within category. Both reading contexts share the primary counts. Qualtrics retains control of group and position randomization.
4. Database transactions serialize new allocations for each preferred topic. Responses retain their assignment on retry. An unseen reservation stops influencing allocation after 30 minutes or on completion. Previously observed displays remain. Reports are accepted for up to six hours from reservation, including late arrivals after submission. Expiry is evaluated at query time.
5. The position and article must match the validated list. Only a valid display report changes the shown count and each slot counts once. Completion never infers missing displays. A receipt indicates that the reader script reported a visible article card. It cannot establish attention or time spent reading.

Exposure balance is conditional on the eligible pool, arrival order, dropouts and receipt delivery. HighP uses all four cross-topic articles of its level. Their exposure differences after dropouts cannot be corrected by substituting articles from a different level. The service does not impose participant quotas or change experimental groups.

## Monitoring

Open `/admin` over HTTPS with HTTP Basic authentication. Refresh to see the current run. Counts of assignments, confirmed lists, six displays and submissions refer to responses. Shown articles and in reserve refer to article slots. The three authenticated exports are:

- `/admin/coverage.csv` gives 576 eligible article-by-stratum rows including zeros.
- `/admin/assignments.csv` gives one row per reservation including zero displays, counts of shown and held slots, and a review flag for submissions with missing receipts.
- `/admin/displays.csv` gives one row per confirmed display with the assigned group, order, position, article and timestamps.

Join aid to Qualtrics Assignment_ID for reconciliation. The app persists keyed identifiers, profile, allocation and timing metadata. Raw response IDs, survey answers, Prolific IDs and IP addresses are not written to the application tables. Network infrastructure may process request metadata separately. Restrict exports and review hosting logs and retention before collection. Treat missing receipts as a technical review signal. Never use a missing receipt alone to reject a participant.

## Recovery

One transient database retry is built in. Failure is explicit and there is no fallback to another pool or a process-local counter. On an outage, pause new entries, check database access, the original run label, keys and material fingerprint, then verify readiness. Preserve the database and use the same assignment for retries. Reconcile workflow deliveries against the two response-level records before replaying a completion. Replaying a valid completion is safe. Never create displays from a completion or replay another participant's list.

# V4Career pre-scraping preview

## What it does

`n8n_bridge.py` now exposes `POST /api/preview`. It runs only:

- `scripts/run_jobspy.py` with the same roles, locations, sites, 15 results/search and 48-hour filter configured in the bridge, plus `--dry-run`.
- `scripts/run_six_portals.py` with all configured public-feed collectors, cap 20/source, 48-hour filter and `--dry-run`.

It does not invoke `scripts/run_source_apify.py`, the Apify client, or any Apify actor. The status response explicitly reports `apify_actors_launched: 0`. Paid Apify source counts are marked unavailable because no verified free count endpoint has been configured for those actors. Do not interpret free-source counts as predictions of Apify actor output.

## Run

Start the bridge as usual:

```powershell
python n8n_bridge.py
```

From PowerShell, submit a preview (replace the token locally; do not share it):

```powershell
$headers = @{ Authorization = "Bearer $env:V4CAREER_BRIDGE_TOKEN" }
$preview = Invoke-RestMethod -Method Post `
  -Uri "http://localhost:8765/api/preview" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{}'
$preview
```

Poll the returned job ID:

```powershell
Invoke-RestMethod -Method Get `
  -Uri "http://localhost:8765/api/status?job_id=$($preview.job_id)" `
  -Headers $headers
```

The detailed console output is also written to `logs/n8n_bridge/<jobid>_preview.log`.

## n8n

Add an HTTP Request node:

- Method: `POST`
- URL: `http://host.docker.internal:8765/api/preview` (for n8n in Docker on the same Windows machine)
- Authentication header: `Authorization: Bearer <V4CAREER_BRIDGE_TOKEN>`
- Body: JSON `{}`

Then poll the existing `/api/status?job_id=...` endpoint using the returned `job_id`.

## Notes

- Preview is not a guarantee of the number an Apify actor will return.
- JobSpy and public-feed preview requests still contact third-party job sites/APIs and can be rate-limited; they are not Apify actor runs.
- `--dry-run` prevents database writes, not external HTTP requests.
- The preview's JobSpy output and progress files are isolated under `logs/n8n_bridge/preview_jobspy`.

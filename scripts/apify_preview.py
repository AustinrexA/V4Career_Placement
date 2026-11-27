import os
import json
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path
from datetime import datetime

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:
    pass

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collectors.source_catalog import DEFAULT_APIFY_ACTORS

GROUPS = {
    "COLLECTOR1": ["CUTSHORT", "WELLFOUND", "UNSTOP", "FOUNDIT"],
    "COLLECTOR2": ["TIMESJOBS", "HIRIST"],
    "COLLECTOR3": ["INSTAHYRE", "FRESHERSWORLD", "INTERNSHALA", "SHINE_COM"],
}

NAMES = {
    "NAUKRI": "Naukri",
    "CUTSHORT": "CutShort",
    "WELLFOUND": "Wellfound",
    "UNSTOP": "Unstop",
    "FOUNDIT": "Foundit",
    "TIMESJOBS": "TimesJobs",
    "HIRIST": "Hirist",
    "INSTAHYRE": "Instahyre",
    "FRESHERSWORLD": "Freshersworld",
    "INTERNSHALA": "Internshala",
    "SHINE_COM": "Shine",
}

def get_token(group):
    if group:
        token = (
            os.getenv(f"APIFY_API_TOKEN_{group}", "").strip()
            or os.getenv(f"APIFY_API_TOKEN_COLLECTOR_{group[-1]}", "").strip()
        )
        if token:
            return token
    return os.getenv("APIFY_API_TOKEN", "").strip()

def api_get(path, token):
    separator = "&" if "?" in path else "?"
    url = "https://api.apify.com/v2/" + path + separator + urllib.parse.urlencode({"token": token})
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))

def preview_actor(key, group):
    actor_id = os.getenv(f"APIFY_ACTOR_{key}", "").strip()

    if not actor_id and key == "NAUKRI":
        actor_id = os.getenv("APIFY_NAUKRI_ACTOR_ID", "").strip()

    if not actor_id:
        actor_id = DEFAULT_APIFY_ACTORS.get(key, "")

    approved = os.getenv(
        f"APIFY_ACCESS_APPROVED_{key}", "false"
    ).strip().lower() == "true"

    if not approved:
        return {"status": "Not approved"}

    if not actor_id:
        return {"status": "Actor not configured"}

    token = get_token(group)
    if not token:
        return {"status": "Account token missing"}

    try:
        encoded_actor = urllib.parse.quote(actor_id, safe="~")
        run_response = api_get(
            f"actors/{encoded_actor}/runs/last?status=SUCCEEDED",
            token
        )
        run = run_response.get("data", run_response)

        dataset_id = run.get("defaultDatasetId")
        if not dataset_id:
            return {"status": "No previous dataset"}

        dataset_response = api_get(
            f"datasets/{urllib.parse.quote(dataset_id, safe='')}",
            token
        )
        dataset = dataset_response.get("data", dataset_response)

        return {
            "status": "Available",
            "count": dataset.get("itemCount", 0),
            "run_date": run.get("finishedAt") or run.get("startedAt") or "Unknown",
            "actor_id": actor_id,
        }

    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {"status": "No successful run found"}
        if exc.code == 401:
            return {"status": "Authentication failed"}
        if exc.code == 403:
            return {"status": "Access denied"}
        if exc.code == 429:
            return {"status": "API rate limited"}
        return {"status": f"Apify API error ({exc.code})"}
    except Exception as exc:
        return {"status": f"Error: {type(exc).__name__}"}

def main():
    portals = [("NAUKRI", None)]
    for group, keys in GROUPS.items():
        portals.extend((key, group) for key in keys)

    total = 0
    available = 0

    print("\nV4CAREER - APIFY HISTORICAL PREVIEW")
    print("=" * 78)
    print(f"{'Portal':<18} {'Previous items':>16}   {'Status':<28}")
    print("-" * 78)

    for key, group in portals:
        result = preview_actor(key, group)
        name = NAMES.get(key, key)

        if result["status"] == "Available":
            count = result["count"]
            total += count
            available += 1
            count_text = str(count)
            status = "Available"
        else:
            count_text = "-"
            status = result["status"]

        print(f"{name:<18} {count_text:>16}   {status:<28}")

        if result.get("run_date"):
            print(f"  Last successful run: {result['run_date']}")

    print("-" * 78)
    print(f"Actors with historical counts: {available}/{len(portals)}")
    print(f"Total previous dataset items: {total}")
    print("New actor runs launched: 0")
    print("Database writes: 0")
    print("=" * 78)
    print("NOTE: These are historical dataset counts, not live job estimates.")
    print("They may include old, duplicate, or non-India/non-IT jobs.\n")

if __name__ == "__main__":
    main()

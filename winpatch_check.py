#!/usr/bin/env python3
"""
Windows security patch check -> one JSON hand-off file per run (for a ServiceNow change).

Standalone version of the dev Azure Function. Python 3.10+, standard library only.

Each run:
  1. Get catalog entries released since midnight UTC, LOOKBACK days ago (Graph, or --input file).
  2. Keep Windows quality or .NET entries classified "security".
  3. New = kept entries not already in the state file.
  4. --seed: record new entries in the state file, write NO hand-off file.
     Normal: write ONE hand-off file, THEN record the entries in the state file.

Exit codes: 0 = ran OK (file written or nothing new), 1 = error, 2 = usage/setup problem.
stdout: the path of the hand-off file written (empty if none). Logs go to stderr.

Credentials (env vars), first match wins:
  GRAPH_TOKEN                                   ready-made access token (testing only)
  AZURE_TENANT_ID + AZURE_CLIENT_ID + AZURE_CLIENT_SECRET   app registration (client credentials)
App registration needs Microsoft Graph APPLICATION permission WindowsUpdates.ReadWrite.All
(admin consent). There is no read-only alternative.
"""
import argparse
import datetime as dt
import json
import logging
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

GRAPH = "https://graph.microsoft.com/beta/admin/windows/updates/catalog/entries"
NS = "microsoft.graph.windowsUpdates."
KINDS = {f"#{NS}qualityUpdateCatalogEntry": "Windows", f"#{NS}dotNetUpdateCatalogEntry": ".NET"}
RELEASE_TYPES = {"B": "Patch Tuesday (B)", "OOB": "Out-of-band (OOB)", "D": "Preview (D)"}
SCHEMA_VERSION = "1.0"
SOURCE = "Microsoft Graph beta: /admin/windows/updates/catalog/entries"
STATE_VERSION = 1

log = logging.getLogger("winpatch")


class SetupError(Exception):
    """Missing credentials, missing state file without --seed, etc. (exit 2)."""


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


# --- Graph -----------------------------------------------------------------

def get_token():
    if os.environ.get("GRAPH_TOKEN"):
        return os.environ["GRAPH_TOKEN"]
    tenant, cid, secret = (os.environ.get(k) for k in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET"))
    if not (tenant and cid and secret):
        raise SetupError("No credentials: set GRAPH_TOKEN, or AZURE_TENANT_ID + AZURE_CLIENT_ID + AZURE_CLIENT_SECRET "
                         "(or use --input to run against a saved response).")
    body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid, "client_secret": secret,
                                   "scope": "https://graph.microsoft.com/.default"}).encode()
    url = f"https://login.microsoftonline.com/{urllib.parse.quote(tenant)}/oauth2/v2.0/token"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=60) as resp:
            return json.load(resp)["access_token"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Token request failed {e.code}: {e.read().decode(errors='replace')[:1000]}") from e


def fetch_catalog(token, since):
    """Catalog entries released since `since`, with productRevisions; follows paging."""
    params = {
        "$filter": f"releaseDateTime ge {iso(since)}",
        "$expand": f"{NS}qualityUpdateCatalogEntry/productRevisions,{NS}dotNetUpdateCatalogEntry/productRevisions",
    }
    url = GRAPH + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    entries = []
    while url:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                page = json.load(resp)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Graph error {e.code}: {e.read().decode(errors='replace')[:2000]}") from e
        entries += page.get("value", [])
        url = page.get("@odata.nextLink")
    return entries


def load_input(path):
    """Saved Graph response (JSON with a "value" list); leading notes before the JSON are ignored."""
    text = Path(path).read_text()
    return json.loads(text[text.index("{"):]).get("value", [])


# --- Rule + shaping --------------------------------------------------------

def is_match(e):
    """Windows quality or .NET entry, classified as security."""
    return e.get("@odata.type") in KINDS and e.get("qualityUpdateClassification") == "security"


def state_key(e):
    """Catalog id alone is NOT unique (reused across OOBs) -> id + release date."""
    return f"{e['id']}_{parse_time(e['releaseDateTime']):%Y%m%d}"


def kb_numbers(e):
    return sorted({(r.get("knowledgeBaseArticle") or {}).get("id") for r in e.get("productRevisions") or []} - {None})


def to_record(e):
    kind = KINDS[e["@odata.type"]]
    suffix = (e.get("shortName") or "").rpartition(" ")[2]
    sev = e.get("cveSeverityInformation") or {}
    revisions = []
    for r in e.get("productRevisions") or []:
        kb = r.get("knowledgeBaseArticle") or {}
        revisions.append({
            "product": r.get("product"),
            "version": r.get("version"),
            "kb": kb.get("id"),
            "kbUrl": kb.get("url"),
            "build": r.get("id") if kind == "Windows" else None,  # .NET 'build' is not an OS build
            "isHotpatch": bool(r.get("isHotpatchUpdate")),
        })
    revisions.sort(key=lambda x: (x["product"] or "", x["version"] or "", x["isHotpatch"]))
    return {
        "catalogId": e.get("id"),
        "kind": kind,
        "displayName": e.get("displayName"),
        "shortName": e.get("shortName"),
        "releaseType": RELEASE_TYPES.get(suffix, suffix or "Unknown"),
        "releaseDateTime": e.get("releaseDateTime"),
        "classification": e.get("qualityUpdateClassification"),
        "maxSeverity": sev.get("maxSeverity"),
        "maxCvssScore": sev.get("maxBaseScore"),
        "isExpeditable": e.get("isExpeditable") if kind == "Windows" else None,
        "revisions": revisions,
    }


def build_document(updates, now, since):
    names = ", ".join(f"{u['kind']} {u['shortName']}" for u in updates)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "runId": now.strftime("%Y%m%dT%H%M%SZ"),
        "generatedAt": iso(now),
        "source": SOURCE,
        "lookbackStart": iso(since),
        "summary": f"Windows patch deployment: {len(updates)} new security update"
                   f"{'s' if len(updates) > 1 else ''}: {names}",
        "updateCount": len(updates),
        "kbs": sorted({r["kb"] for u in updates for r in u["revisions"] if r["kb"]}),
        "updates": updates,
    }


# --- State file ------------------------------------------------------------

def load_state(path, seed):
    if not path.exists():
        if seed:
            return {"version": STATE_VERSION, "handled": {}}
        raise SetupError(f"State file {path} not found. On first use run once with --seed "
                         "(records current updates without writing a hand-off file).")
    state = json.loads(path.read_text())
    if not isinstance(state.get("handled"), dict):
        raise RuntimeError(f"State file {path} is not valid (no 'handled' object).")
    return state


def save_state(path, state):
    """Atomic write: temp file in the same folder, then rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def record(state, entries, source, run_id, file_name, now):
    for e in entries:
        state["handled"][state_key(e)] = {
            "catalogId": e["id"],
            "kind": KINDS[e["@odata.type"]],
            "shortName": e.get("shortName") or "",
            "releaseDateTime": e["releaseDateTime"],
            "kbNumbers": kb_numbers(e),
            "handledAt": iso(now),
            "source": source,          # "announced" (file written) | "seed" (no file)
            "runId": run_id,
            "file": file_name,
        }


# --- One run ---------------------------------------------------------------

def run(*, entries_source, state_path, outdir, lookback_days, seed, now=None):
    """Returns the path of the hand-off file written, or None."""
    now = now or dt.datetime.now(dt.timezone.utc)
    since = (now - dt.timedelta(days=lookback_days)).replace(hour=0, minute=0, second=0, microsecond=0)
    run_id = now.strftime("%Y%m%dT%H%M%SZ")

    state = load_state(state_path, seed)          # before any API call: fail fast on setup problems
    entries = [e for e in entries_source(since) if parse_time(e["releaseDateTime"]) >= since]
    selected = [e for e in entries if is_match(e)]
    new = list({state_key(e): e for e in selected if state_key(e) not in state["handled"]}.values())
    log.info("run %s: %d entries since %s, %d match rule, %d new", run_id, len(entries), iso(since), len(selected), len(new))

    if seed:  # always save, even if empty: the state file's existence marks "seeded"
        record(state, new, "seed", run_id, None, now)
        save_state(state_path, state)
        log.info("SEED: recorded %d entries, no file written: %s", len(new), ", ".join(e.get("shortName", "?") for e in new))
        return None

    if not new:
        log.info("nothing new; no file written")
        return None

    updates = sorted((to_record(e) for e in new), key=lambda u: u["releaseDateTime"])
    doc = build_document(updates, now, since)
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / f"change-request-{run_id}.json"
    with open(out, "x") as f:                      # never overwrite an existing hand-off file
        json.dump(doc, f, indent=2)
        f.write("\n")
    # Record only after the file exists. If this fails, the next run re-reports (possible duplicate).
    record(state, new, "announced", run_id, out.name, now)
    save_state(state_path, state)
    log.info("wrote %s (%s)", out, doc["summary"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default=os.environ.get("WINPATCH_STATE", "state/handled.json"),
                    help="state file (default state/handled.json, env WINPATCH_STATE)")
    ap.add_argument("--outdir", default=os.environ.get("WINPATCH_OUTDIR", "out"),
                    help="folder for hand-off files (default out, env WINPATCH_OUTDIR)")
    ap.add_argument("--lookback-days", type=int, default=int(os.environ.get("WINPATCH_LOOKBACK_DAYS", "7")),
                    help="how far back each run looks (default 7, env WINPATCH_LOOKBACK_DAYS)")
    ap.add_argument("--seed", action="store_true",
                    help="first use only: record current updates without writing a hand-off file")
    ap.add_argument("--input", help="use a saved Graph JSON response instead of calling Graph (testing)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")

    if args.input:
        source = lambda since: load_input(args.input)
    else:
        source = lambda since: fetch_catalog(get_token(), since)
    try:
        out = run(entries_source=source, state_path=Path(args.state), outdir=Path(args.outdir),
                  lookback_days=args.lookback_days, seed=args.seed)
    except SetupError as e:
        log.error("%s", e)
        return 2
    except Exception:
        log.exception("run failed; state not changed for unwritten updates")
        return 1
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# winpatch_check

Checks Microsoft's Windows Update catalog for new **Windows and .NET security updates** and writes **one JSON file per run** covering everything new, ready to open one ServiceNow change. Each update is reported **once**.

Python 3.10+, standard library only. Nothing to install.

## Files

| File | Purpose |
|---|---|
| `winpatch_check.py` | The script |
| `glossary.md` | What each key in the output JSON means |
| `sample-catalog.json` | Saved real Graph response (Nov 2026) for testing without API access |

## How it decides what's new

1. **Lookback:** fetch catalog entries released since midnight UTC, `--lookback-days` ago (default 7). The window is generous on purpose, so late catalog entries and missed runs are still caught.
2. **Rule:** keep only Windows quality or .NET entries classified `security`. Preview (D), non-security OOB, feature, recovery and driver updates are ignored.
3. **State:** skip anything already in the state file (`state/handled.json`). The key is `catalogId_releaseDate`, because Microsoft reuses catalog IDs across out-of-band releases.
4. **Hand-off:** write `out/change-request-<UTC>.json` (never overwritten), **then** record the updates in the state file. If nothing is new, no file is written.

**Seed (first use only):** `--seed` records whatever is in the window **without** writing a file, so the first real run doesn't open a change for old patches. Without a state file the script refuses to run unless `--seed` is given.

## Credentials

| Env var | Use |
|---|---|
| `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` | App registration (normal use) |
| `GRAPH_TOKEN` | A ready-made access token (testing only) |

The app registration needs the Microsoft Graph **Application** permission `WindowsUpdates.ReadWrite.All` with admin consent. No read-only permission exists. Delegated won't work for an unattended job. Store the secret as a **masked, protected** CI variable. It expires (max 24 months).

## Running it

Set the variables in the shell, then run from the folder where `state/` and `out/` should live. Both are created **relative to the current folder** unless `--state` / `--outdir` say otherwise. `read -s` keeps secrets off screen and out of shell history. `export` lasts only for that terminal session.

```bash
# App registration
export AZURE_TENANT_ID="<tenant-id>"
export AZURE_CLIENT_ID="<app-client-id>"
read -s -p "Client secret: " AZURE_CLIENT_SECRET; echo; export AZURE_CLIENT_SECRET

# OR, for a quick test: a token copied from Graph Explorer ("Access token" tab), valid about an hour
read -s -p "Graph token: " GRAPH_TOKEN; echo; export GRAPH_TOKEN

python3 winpatch_check.py --seed    # first run in this location only
python3 winpatch_check.py           # every run after
```

No client secret exists yet. The dev Azure Function uses a managed identity, which only works inside Azure. Until an app registration is created (prod: pending Security approval), test with `GRAPH_TOKEN` or `--input`.

## Usage

```bash
# Test with no API access
python3 winpatch_check.py --input sample-catalog.json --lookback-days 60 --seed   # first time
python3 winpatch_check.py --input sample-catalog.json --lookback-days 60          # -> nothing new

# Real use
python3 winpatch_check.py --seed      # once, on first setup
python3 winpatch_check.py             # every run after that (e.g. hourly)
```

Options (env var in brackets): `--state` [`WINPATCH_STATE`], `--outdir` [`WINPATCH_OUTDIR`], `--lookback-days` [`WINPATCH_LOOKBACK_DAYS`], `--seed`, `--input`.

**Output:** stdout = path of the file written (empty if none). Logs go to stderr.
**Exit codes:** `0` OK (file or nothing new), `1` error (Graph, file, etc.), `2` setup problem (no credentials, not seeded).

## ⚠️ The state file must persist between runs

It's the script's memory. If it's lost, run `--seed` again. Otherwise the script refuses to start, which is deliberate so it never re-reports old patches. In GitLab CI, job workspaces and caches are **not** reliable storage. Keep `state/handled.json` somewhere durable (a fixed runner path, a shared drive, object storage), and point `--state` at it. Don't commit it to the repo.

## Status

- Tested offline against real catalog data; output matches the dev Azure Function byte-for-byte in `updates`.
- **Prod Graph access is not yet granted.** It needs an app registration in the prod tenant plus Security approval for the permission above. Until then, use `--input` or dev-tenant credentials.
- Source API is **Graph beta** only (`/admin/windows/updates/catalog/entries`). No v1.0 exists.
- Known gap: standalone add-ons not in the catalog (e.g. KB5135385) aren't detected.

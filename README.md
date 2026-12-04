# winpatch_check

Finds new **Windows and .NET security updates** in Microsoft's update catalog and writes them to **one JSON file**, ready for opening one ServiceNow change. Each update is reported once. If nothing is new, no file is written.

Needs Python 3.10 or later. There is nothing to install.

| File | Purpose |
|---|---|
| `winpatch_check.py` | The script |
| `glossary.md` | What each key in the JSON file means |
| `sample-catalog.json` | Real catalog data from November 2026, for testing without API access |

## Try it without API access

```bash
T=/tmp/winpatch-test
python3 winpatch_check.py --input sample-catalog.json --state $T/handled.json --outdir $T/out --seed --lookback-days 0
python3 winpatch_check.py --input sample-catalog.json --state $T/handled.json --outdir $T/out --lookback-days 3650
```

The second command writes a sample change file to `/tmp/winpatch-test/out`. Run it again and it reports "nothing new".

## Production setup

### 1. Set the credentials

Set these environment variables wherever the job runs:

| Variable | Value |
|---|---|
| `AZURE_TENANT_ID` | Directory (tenant) ID |
| `AZURE_CLIENT_ID` | Application (client) ID, **not** the Object ID |
| `AZURE_CLIENT_SECRET` | The app registration's client secret. Keep it in a secret store, never in the repo. |

The app registration needs the Microsoft Graph **Application** permission `WindowsUpdates.ReadWrite.All`, with admin consent. Microsoft offers no read-only version.

To set them by hand in a terminal, without showing the secret:

```bash
export AZURE_TENANT_ID="<tenant-id>"
export AZURE_CLIENT_ID="<client-id>"
read -s -p "Client secret: " AZURE_CLIENT_SECRET; echo; export AZURE_CLIENT_SECRET
```

### 2. Choose a permanent location for the state file

The state file, `handled.json`, is the script's memory of which updates it has already reported. **It must survive between runs.** If jobs start with a clean disk, put it on persistent storage.

By default it is written to `state/handled.json` in the folder you run from. Use `--state` to set a fixed path.

### 3. Seed, once

```bash
python3 winpatch_check.py --seed --state /permanent/path/handled.json --outdir /permanent/path/out
```

This marks the last 7 days of updates as already handled and writes no change file, so you don't open a change for old patches. It also tests your credentials: if sign-in or the permission fails, nothing is saved.

**Seed before Patch Tuesday, not just after it.** Otherwise the new release is marked as handled and never gets a change file. If you have to seed in the week after a release, add `--lookback-days 0` and do it at least one day (UTC) after the release date. The next normal run then reports that release.

### 4. Schedule the normal run, hourly

```bash
python3 winpatch_check.py --state /permanent/path/handled.json --outdir /permanent/path/out
```

**Never schedule the command with `--seed`.** It would mark every new update as handled without writing a change file.

## How it decides what is new

1. **Look back:** get everything released in the last 7 days. The overlap between runs catches late catalog entries and covers outages of up to a week.
2. **Filter:** keep Windows and .NET updates classified as `security`. Previews, feature updates, drivers and non-security fixes are ignored.
3. **Compare:** drop anything already in the state file.
4. **Write:** save the rest to `change-request-<UTC time>.json`, then add them to the state file.

## Reference

| Option | Environment variable | Default | Purpose |
|---|---|---|---|
| `--state` | `WINPATCH_STATE` | `state/handled.json` | State file |
| `--outdir` | `WINPATCH_OUTDIR` | `out` | Folder for change files |
| `--lookback-days` | `WINPATCH_LOOKBACK_DAYS` | `7` | Days to look back, from midnight UTC |
| `--seed` | | | First run only: record updates, write no change file |
| `--input` | | | Read a saved catalog response instead of calling Microsoft |

**Output:** the path of the new change file is printed to stdout, or nothing if there isn't one. Logs go to stderr.

| Exit code | Meaning |
|---|---|
| `0` | Success, whether or not there was anything new |
| `1` | The run failed, for example on sign-in, the API or a file |
| `2` | Setup problem: credentials not set, or not seeded yet |

## Troubleshooting

| Problem | Fix |
|---|---|
| `State file ... not found` | Not seeded yet, or the file was lost. Check the path, then seed (step 3). |
| `Token request failed` | Wrong tenant ID, client ID or secret, or the secret has expired. |
| `Graph error 403` | The app is missing the permission or admin consent (step 1). |

For a quick manual test, you can set `GRAPH_TOKEN` to your own access token from Graph Explorer. It lasts about an hour and **overrides the app credentials**, so unset it afterwards.

## Known limits

- The catalog API is only available in Microsoft Graph **beta**, so Microsoft could change it.
- Standalone updates that Microsoft leaves out of the catalog, such as KB5135385, are not detected.

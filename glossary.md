# change-request JSON: Glossary

One file = one run = one change ticket. Times are UTC (ISO 8601). Source: Microsoft Graph Windows Update catalog (beta).

## Top level

| Key | Meaning |
|---|---|
| `schemaVersion` | Version of this file format. Changes if keys are added, renamed or removed. |
| `runId` | Unique ID of the run that produced the file (UTC timestamp). Also in the file name. |
| `generatedAt` | When the file was created. |
| `source` | API the data came from. |
| `lookbackStart` | Earliest release date included in this run. |
| `summary` | One-line description; suitable as the ticket's short description. |
| `updateCount` | Number of items in `updates`. |
| `kbs` | Every KB in the file, de-duplicated and sorted. |
| `updates` | The security updates covered by this change (list). |

## `updates[]`: one per Microsoft release

| Key | Meaning |
|---|---|
| `catalogId` | Microsoft's catalog ID for the release. **Not unique on its own**: Microsoft sometimes reuses it across out-of-band releases. Use with `releaseDateTime`. |
| `kind` | `Windows` (cumulative/hotpatch update) or `.NET`. |
| `displayName` | Microsoft's full name for the release. |
| `shortName` | Release label: `YYYY.MM B` = Patch Tuesday, `YYYY.MM OOB` = out-of-band. |
| `releaseType` | `shortName` in words: `Patch Tuesday (B)` or `Out-of-band (OOB)`. |
| `releaseDateTime` | Release date per Microsoft (usually midnight UTC). |
| `classification` | Always `security` (only security releases are included). |
| `maxSeverity` | Highest CVE severity in the release (e.g. `critical`, `important`). `null` if Microsoft doesn't provide it. |
| `maxCvssScore` | Highest CVSS base score (0–10). `null` if not provided. |
| `isExpeditable` | `true` if the release can be pushed as an expedited update via Intune / Autopatch. `null` for .NET. |
| `revisions` | The release's KB per OS version (list). |

## `revisions[]`: one per OS version (and type)

| Key | Meaning |
|---|---|
| `product` | OS, e.g. `Windows 11`, `Windows 10`. |
| `version` | OS version, e.g. `25H2`. |
| `kb` | Knowledge Base article number of the update for this OS version. |
| `kbUrl` | Microsoft support page for that KB. |
| `build` | OS build after installing (e.g. `10.0.26200.9974`). `null` for .NET. |
| `isHotpatch` | `true` = hotpatch KB (no restart; hotpatch-enrolled devices only). `false` = standard cumulative update. |

**Note:** One version can appear twice in the same release: once as `Standard` and once as `Hotpatch` (different KB and build).

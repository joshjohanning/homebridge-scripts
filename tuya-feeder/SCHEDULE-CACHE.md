# Local schedule cache

The schedule controller can run without a Tuya Cloud API key after initializing a valid cache. It uses local DP 207 reports to confirm writes; on-demand local status queries remain unsupported by the tested firmware. No persistent listener is started.

## Behavior

- By default, the first schedule operation initializes the device-bound cache from the cloud. Subsequent schedule operations attempt cloud reconciliation after 15 minutes. If the cloud is unavailable, a valid cache is used.
- Set the optional boolean `schedule_local_only` to `true` in the private device configuration to disable automatic full-schedule cloud imports and, by default, all automatic cloud access for schedule operations. This does not disable cloud access in the separate connectivity monitor or Homebridge Tuya plugin.
- Optionally set `schedule_mode_reconcile_seconds` to a positive integer (recommended: `3600`) alongside `schedule_local_only: true`. Only `sync` attempts a cloud read at that interval, importing just a recognized regular/vacation mode into the existing cached schedule. No device writes are performed and unrelated records and meal definitions are never imported. The default (omitted or zero) leaves strict local-only behavior unchanged. Invalid interval values also disable the check.
- A mode change writes the complete schedule once, preserves unrelated records from the cached schedule and waits for a matching full DP 207 report. An uncertain or failed write invalidates the cache; there are no automatic write retries.
- `sync` reports the cached mode. `preview-regular` and `preview-vacation` do not write to the feeder. `refresh-schedule` explicitly reads from the cloud even in local-only mode; `seed-schedule` accepts an independently verified complete schedule on standard input without a device write.

## Upgrade

From this project's directory, run `python3 -m unittest -v test_feeder.py`. Provision the cache directory defined by `STATE_DIR` in `feeder.py` with owner and group of the Homebridge service account and mode 0700. Install the updated controller in the existing script location with the same permissions as before. Run `feeder.py refresh-schedule`, then `feeder.py preview-vacation` and `feeder.py sync` as the Homebridge service account. To opt into local-only mode after initialization, add `"schedule_local_only": true` to the private device configuration. Existing Homebridge command paths do not change.

## Optional hourly mode-only reconciliation

After initializing the cache and upgrading the script, add these options to the existing private device configuration (retain all other fields):

```json
{
  "schedule_local_only": true,
  "schedule_mode_reconcile_seconds": 3600
}
```

The existing Homebridge sync command polls the cache as before. A cloud check is due on the first sync with an older cache lacking mode-check metadata, then once per configured interval, including after a failed check. A confirmed local write also starts a new interval to allow cloud propagation. No separate timer, listener, or Homebridge configuration change is required.

If the app switches exactly the six managed entries between known modes, the switch reflects that mode at the next due successful sync. The cache preserves its original record definitions and unmanaged meals. Malformed cloud data, unknown/mixed modes, changed managed times/portions, and unavailable credentials do not overwrite the cache. A missing or invalidated cache still requires explicit initialization. A full cloud import remains available only via the explicit refresh command in this mode.

## Limitations

The local report is not independent proof of durable storage or successful physical feeding. A cached schedule can become stale after external app changes, feeder resets, or restoration from backup. Refresh or reseed from a verified current schedule before using the switches after such events. With strict local-only mode, app changes are not automatically reflected. With optional mode-only reconciliation, an unambiguous mode change is reflected after the next successful due sync; changes to meal definitions are intentionally not imported. In both modes, changed times, portions, or added/deleted meals could be overwritten by the next local write. Do not commit cache files, device configuration, or credentials. The offline tests do not exercise a physical feeder.

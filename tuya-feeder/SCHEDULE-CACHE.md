# Local schedule cache

The schedule controller can run without a Tuya Cloud API key after initializing a valid cache. It uses local DP 207 reports to confirm writes; on-demand local status queries remain unsupported by the tested firmware. No persistent listener is started.

## Behavior

- By default, the first schedule operation initializes the device-bound cache from the cloud. Subsequent schedule operations attempt cloud reconciliation after 15 minutes. If the cloud is unavailable, a valid cache is used.
- Set the optional boolean `schedule_local_only` to `true` in the private device configuration to disable automatic cloud access for schedule operations. This does not disable cloud access in the separate connectivity monitor or Homebridge Tuya plugin.
- A mode change writes the complete schedule once, preserves unrelated records from the cached schedule and waits for a matching full DP 207 report. An uncertain or failed write invalidates the cache; there are no automatic write retries.
- `sync` reports the cached mode. `preview-regular` and `preview-vacation` do not write to the feeder. `refresh-schedule` explicitly reads from the cloud even in local-only mode; `seed-schedule` accepts an independently verified complete schedule on standard input without a device write.

## Upgrade

From this project's directory, run `python3 -m unittest -v test_feeder.py`. Provision the cache directory defined by `STATE_DIR` in `feeder.py` with owner and group of the Homebridge service account and mode 0700. Install the updated controller in the existing script location with the same permissions as before. Run `feeder.py refresh-schedule`, then `feeder.py preview-vacation` and `feeder.py sync` as the Homebridge service account. To opt into local-only mode after initialization, add `"schedule_local_only": true` to the private device configuration. Existing Homebridge command paths do not change.

## Limitations

The local report is not independent proof of durable storage or successful physical feeding. A cached schedule can become stale after external app changes, feeder resets, or restoration from backup. Refresh or reseed from a verified current schedule before using the switches after such events. In local-only mode a mode-only app change may not be reflected until the next local command; changed times, portions, or added/deleted meals could be overwritten. Do not commit cache files, device configuration, or credentials. The offline tests do not exercise a physical feeder.

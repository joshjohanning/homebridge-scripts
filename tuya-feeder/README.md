# Tuya pet feeder scripts

Working Raspberry Pi scripts for a LeeKooLuu V330L/Q01-style Tuya feeder with camera. This is a snapshot of the currently tested hybrid local/cloud approach, not a generic Tuya feeder implementation.

## Files

- `feeder.py`: local one-portion dispensing and regular/vacation schedule switching.
- `monitor.py`: LAN ping and cloud connectivity checks, ntfy warnings and recovery notifications.
- `test_monitor.py`: offline unit tests for alert state, recovery and notification retries.
- `listen.py`: diagnostic for unsolicited LAN datapoint reports, with a persistent socket and heartbeats.
- `device.example.json`: placeholder local configuration.
- `requirements.txt`: dependencies (TinyTuya 1.22.0 and requests 2.34.2).
- `systemd/`: actual service and timer definitions from the Pi.

## Existing deployment

The scripts are installed in `/opt/tuya-feeder`, using the Python virtual environment at `/opt/tuya-feeder/venv`. The Homebridge Linux service account must exist.

For a new installation on Debian/Raspberry Pi OS, from the repository's `tuya-feeder` directory:

```sh
sudo apt install python3-venv iputils-ping
sudo install -d -o root -g homebridge -m 0750 /opt/tuya-feeder
sudo python3 -m venv /opt/tuya-feeder/venv
sudo /opt/tuya-feeder/venv/bin/python -m pip install -r requirements.txt
sudo install -o root -g root -m 0755 feeder.py monitor.py listen.py /opt/tuya-feeder/
```

For the first installation only, create the private config if it doesn't already exist:

```sh
sudo test -e /opt/tuya-feeder/device.json || sudo install -o root -g homebridge -m 0640 device.example.json /opt/tuya-feeder/device.json
sudoedit /opt/tuya-feeder/device.json
```

Supply the real device ID, LAN IP and local key. Do not overwrite an existing device configuration or commit it. Restrict access to the Homebridge service account and root. The Python virtual environment and scripts must be readable/executable by that account.

The feeder and monitor use the existing Homebridge Tuya platform credentials from `/var/lib/homebridge/config.json` for cloud requests. They do not require another copy of those credentials. The monitor requires `NTFY_URL` from `/etc/restic/ntfy.conf`, the existing private environment file shared with the backup notification setup. Never commit its contents. The systemd service runs as `homebridge:homebridge` and systemd creates `/var/lib/tuya-feeder-monitor` with mode 0750. The timer starts 30 seconds after boot and runs approximately once a minute.

```sh
sudo -u homebridge /opt/tuya-feeder/feeder.py check
sudo -u homebridge /opt/tuya-feeder/feeder.py preview-regular
sudo -u homebridge /opt/tuya-feeder/feeder.py preview-vacation
sudo -u homebridge /opt/tuya-feeder/feeder.py sync
```

Homebridge commands use `feeder.py feed` for a momentary feeding switch and `feeder.py vacation` / `feeder.py regular` for a stateful vacation switch. The `sync` action returns its current state as JSON. Manual dispensing is unconfirmed at the point the write returns; do not automatically retry it.

The schedule constants in the snapshot match the original tested setup and are device/schedule-specific, not universal defaults. Inspect your own schedule and adapt these constants before using any schedule write action. The code preserves unrelated records and rejects missing or duplicate managed records. Always use the preview commands first. The original device schedules remain in Smart Life.

### Install the monitor service (new deployment)

From the repository's `tuya-feeder` directory, after installing the scripts, virtual environment and private configuration under `/opt/tuya-feeder`, ensure `monitor.py` and `feeder.py` are executable and the Homebridge account can read the required configuration. Ensure `/etc/restic/ntfy.conf` exists and contains the private `NTFY_URL` environment variable; use an alternative private environment file and adjust the service if not sharing the backup notification setup.

```sh
sudo chmod 755 /opt/tuya-feeder/monitor.py /opt/tuya-feeder/feeder.py
sudo install -m 0644 systemd/tuya-feeder-monitor.service /etc/systemd/system/
sudo install -m 0644 systemd/tuya-feeder-monitor.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tuya-feeder-monitor.timer
systemctl list-timers --all tuya-feeder-monitor.timer
sudo journalctl -u tuya-feeder-monitor.service -n 30 --no-pager
```

The service is a static oneshot; enable the timer, not the service.

### Monitoring behavior

- Reserve the feeder's IP address in the router's DHCP settings and keep `device.json` in sync. A router reboot or DHCP address change can otherwise look like a LAN outage.
- LAN: checks approximately once per minute, warns after five consecutive failures, and reports recovery after two consecutive successful checks.
- Cloud: normally checks every 15 minutes, confirms offline or unknown after two matching observations, and reports recovery on a successful online observation. A confirmed LAN recovery also triggers a fresh cloud check.
- LAN and cloud warnings and recoveries are independent; a LAN recovery does not claim cloud recovery. Each notification is sent on a transition, with approximate observed duration in recovery messages when known. Cloud durations reflect sampling time, not exact device downtime.
- Notification failures retain the pending alert state and are retried on later checks if the condition persists. Existing state is migrated automatically; legacy alerts lack a recorded cause and start time, so their cause is inferred from available state and duration may be unavailable.
- Monitoring checks connectivity only; it does not prove that scheduled feeding or camera recordings succeeded. There are no automatic reboot or dispensing actions.

### Update an existing monitor

From the updated repository's `tuya-feeder` directory:

```sh
python3 -m unittest -v test_monitor.py
sudo systemctl stop tuya-feeder-monitor.timer
sudo systemctl stop tuya-feeder-monitor.service
sudo install -o root -g root -m 0755 monitor.py /opt/tuya-feeder/monitor.py
sudo systemctl start tuya-feeder-monitor.timer
sudo systemctl start tuya-feeder-monitor.service
sudo journalctl -u tuya-feeder-monitor.service -n 10 --no-pager
sudo cat /var/lib/tuya-feeder-monitor/state.json
```

No changes to Homebridge, the feeder configuration, existing virtual environment, or systemd definitions are necessary. Do not delete the monitor state when updating. The transition tests run without any device access or external dependencies.

## Local protocol findings (December 21, 2026)

Product ID: `ps9wxfltwtga7vai`. Tested TinyTuya 1.22.0 using protocol 3.3 and device type `device22`.

| DP | Cloud model code | Access | Local evidence / meaning |
| --- | --- | --- | --- |
| 103 | basic_flip | RW | Observed true/false after app toggle. |
| 106 | motion_sensitivity | RW | Observed enum "1"/"0"; model defines low/medium/high as 0/1/2. |
| 109 | sd_storge | RO | SD capacity string; not locally tested. |
| 110 | sd_status | RO | SD status 1–5; not locally tested. |
| 111 | sd_format | RW | Destructive format command; not tested. |
| 113 | motion_record | RW | Motion-only recording; not tested. |
| 115 | movement_detect_pic | RO | Repeated distinct Base64 JSON motion reports with image references; no clear event observed. |
| 117 | sd_format_state | RO | Format progress/errors; not tested. |
| 134 | motion_switch | RW | Observed false/true after app toggle. |
| 150 | record_switch | RW | SD recording enablement; not tested. |
| 151 | record_mode | RW | Enum 1 event, 2 continuous; not tested. |
| 201 | feed_num | RW | Local one-portion write works; reports positive portions or model-defined errors -2000 busy, -2001 failure. |
| 202 | food_weight | RO | Weight per portion in grams, scale 1; not locally observed. |
| 203 | feed_control | RW | Model describes control command followed by history data; value 1 observed after app feeding; command meanings unverified. |
| 204 | realtime_data | RO | Encoded real-time status; not locally observed. |
| 205 | weight | RW | Model describes hundreds digit as remote feeding enablement and lower digits as automatic portions; unverified. |
| 206 | history_data | RO | Packed history/error data; not locally observed. |
| 207 | schedule | RW | Local write and app-triggered reports confirmed. |
| 231 | feed_report | RO | Model defines 0 failure, 1–20 portions dispensed; not locally observed. |

Numeric IDs and access modes come from the read-only Tuya cloud thing model endpoint (`/v2.0/cloud/thing/{device_id}/model`, model ID `0000004a2b`). Model metadata is not proof of local firmware support. SD recording settings were not tested because no card was installed.

The model describes DP 206 as four packed bytes, high to low: error type (1 empty, 2 insufficient food, 3 blockage), feeding type (description mentions automatic, manual and Alexa), actual portions, and incrementing report ID. Exact encoding and the declared scale of 1 require validation against real reports; do not deliberately jam or empty the feeder to test it.

The observed DP 207 schedule consists of 15-character hexadecimal records, differing from the cloud model's binary/base64 description. The existing script matches the first eight characters and changes only the enabled flag at index 8. It reads and verifies the entire schedule through Tuya Cloud, while sending the change over LAN.

Initial local status polling returned `None`, including explicit DP 207 and DP 1 + 207 queries. An `updatedps([207])` request returned error 904 and subsequent connections failed temporarily; causation is not established. A standard command 10 query returned error 905, which does not prove the packet reached the feeder. Avoid repeating these tests without further protocol research. The feeder recovered. See the [TinyTuya investigation #788](https://github.com/jasonacox/tinytuya/issues/788). A similar feeder is described in [Tuya Local #5843](https://github.com/make-all/tuya-local/issues/5843), including a reported reboot after updatedps. Meanwhile, the persistent connection successfully delivered unsolicited updates. Thus local motion and schedule reports are confirmed, but initial state retrieval remains unresolved. A fully local schedule switch must reliably obtain an initial schedule, preserve unrelated records, and verify writes without cloud credentials. Motion could likely be modeled as an event with a timed reset, but that is not implemented here.

## Diagnostic

Run the listener temporarily using the existing virtual environment. It sends an immediate heartbeat and periodic heartbeats, but deliberately skips initial status polling:

```sh
sudo /opt/tuya-feeder/venv/bin/python -u /opt/tuya-feeder/listen.py
```

Trigger motion or make a deliberate change in Smart Life and observe the corresponding datapoints. Stop with Ctrl+C. Avoid concurrent local feeding/schedule commands while testing a persistent socket. The listener prints raw reports: redact device-specific image references, tokens and personal schedule data before sharing logs.

## Follow-up

- Investigate reliable local status retrieval and DP 207 readback.
- Validate DP 203 command meanings and local DP 202/204/205/206/231 reports against the cloud model.
- Investigate tuya-local initialization requirements for devices without initial status responses.
- Investigate motion reset behavior and a suitable event-to-sensor mapping.
- Candidate product-ID mapping prepared in [the Tuya Local fork](https://github.com/joshjohanning/tuya-local/tree/feat/leekooluu-q01-pet-feeder); actual Home Assistant integration has not been tested, and upstream submissions are currently restricted.
- Native HKSV and go2rtc streaming are separate projects; no camera configuration or credentials are included here.

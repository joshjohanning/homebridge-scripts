# Tuya pet feeder scripts

Working Raspberry Pi scripts for a LeeKooLuu V330L/Q01-style Tuya feeder with camera. This is a snapshot of the currently tested hybrid local/cloud approach, not a generic Tuya feeder implementation.

## Files

- `feeder.py`: local one-portion dispensing and regular/vacation schedule switching.
- `monitor.py`: LAN ping and cloud connectivity checks, ntfy warnings and recovery notifications.
- `listen.py`: diagnostic for unsolicited LAN datapoint reports, with a persistent socket and heartbeats.
- `device.example.json`: placeholder local configuration.
- `requirements.txt`: dependencies (TinyTuya 1.22.0 tested; requests version not captured).
- `systemd/`: actual service and timer definitions from the Pi.

## Existing deployment

The scripts are installed in `/opt/tuya-feeder`, using the Python virtual environment at `/opt/tuya-feeder/venv`. Create the virtual environment there, install the requirements, and copy `device.example.json` to `device.json` with the real device ID, LAN IP and local key. Restrict the directory and configuration to root and the Homebridge service account; do not commit the live configuration.

The feeder and monitor use the existing Homebridge Tuya platform credentials from `/var/lib/homebridge/config.json` for cloud requests. They do not require another copy of those credentials. The monitor requires `NTFY_URL` from `/etc/restic/ntfy.conf`, the existing private environment file shared with the backup notification setup. Never commit its contents. The systemd service runs as `homebridge:homebridge` and systemd creates `/var/lib/tuya-feeder-monitor` with mode 0750. The timer starts 30 seconds after boot and runs approximately once a minute.

```sh
/opt/tuya-feeder/feeder.py check
/opt/tuya-feeder/feeder.py preview-regular
/opt/tuya-feeder/feeder.py preview-vacation
/opt/tuya-feeder/feeder.py sync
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

The service is a static oneshot; enable the timer, not the service. This documents the existing working deployment; no installation or changes to the production Pi were performed by creating this branch.

## Local protocol findings (December 21, 2026)

Product ID: `ps9wxfltwtga7vai`. Tested TinyTuya 1.22.0 using protocol 3.3 and device type `device22`.

| DP | Evidence |
| --- | --- |
| 115 | Repeated distinct motion events received locally; Base64-encoded JSON includes a cloud JPEG reference. No motion-clear report observed during testing. |
| 201 | Local manual-feed write, plus unsolicited reports during app-triggered dispensing. |
| 203 | Value 1 observed shortly after one-portion app feeding; exact meaning still needs validation. |
| 207 | Schedule write works locally; unsolicited schedule changes also received after editing in Smart Life. |
| 231 | Meaning/behavior not established. |

DP 207 consists of 15-character hexadecimal records. The existing script matches the first eight characters and changes only the enabled flag at index 8. It reads and verifies the entire schedule through Tuya Cloud, while sending the change over LAN.

Initial local status polling returned `None`, yet the persistent connection successfully delivered unsolicited updates. Thus local motion and schedule reports are confirmed, but initial state retrieval remains unresolved. A fully local schedule switch must reliably obtain an initial schedule, preserve unrelated records, and verify writes without cloud credentials. Motion could likely be modeled as an event with a timed reset, but that is not implemented here.

## Diagnostic

Run the listener temporarily using the existing virtual environment:

```sh
sudo /opt/tuya-feeder/venv/bin/python -u /opt/tuya-feeder/listen.py
```

Trigger motion or make a deliberate change in Smart Life and observe the corresponding datapoints. Stop with Ctrl+C. Avoid concurrent local feeding/schedule commands while testing a persistent socket. The listener prints raw reports: redact device-specific image references, tokens and personal schedule data before sharing logs.

## Follow-up

- Investigate reliable local status retrieval and DP 207 readback.
- Determine DP 203 and DP 231 semantics and other useful status datapoints.
- Investigate motion reset behavior and a suitable event-to-sensor mapping.
- Prepare a separate tuya-local device definition/contribution after the mapping is validated.
- Native HKSV and go2rtc streaming are separate projects; no camera configuration or credentials are included here.

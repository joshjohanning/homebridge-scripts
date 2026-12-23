#!/opt/tuya-feeder/venv/bin/python

import argparse
import contextlib
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path("/opt/tuya-feeder")
CONFIG = Path("/var/lib/homebridge/config.json")
STATE_DIR = Path("/var/lib/homebridge/tuya-feeder-state")

REGULAR = {"7f120001", "7f180001", "7f220001"}
VACATION = {"7f120002", "7f180002", "7f220002"}
MANAGED = REGULAR | VACATION
RECORD_LENGTH = 15
CLOUD_INTERVAL = 900


class CloudUnavailable(RuntimeError):
    pass


def read_cloud_schedule(config):
    # Credentials are needed only for cloud initialization/reconciliation.
    try:
        import tinytuya
        hb = json.loads(CONFIG.read_text())
        opts = next(p["options"] for p in hb["platforms"]
                    if p["platform"] == "TuyaPlatform")
        cloud = tinytuya.Cloud(
            apiRegion="us",
            apiKey=opts["accessId"],
            apiSecret=opts["accessKey"],
            apiDeviceID=config["id"]
        )
        result = cloud.getstatus(config["id"])
    except Exception:
        raise CloudUnavailable("Unable to read Tuya Cloud schedule") from None

    if not isinstance(result, dict) or not result.get("success"):
        raise CloudUnavailable("Unable to read Tuya Cloud schedule")

    for dp in result.get("result", []):
        if dp["code"] == "schedule":
            return dp["value"]

    raise RuntimeError("Cloud response has no schedule datapoint")


def parse_schedule(raw):
    if (
        not isinstance(raw, str)
        or not re.fullmatch(r"[0-9a-fA-F]+", raw)
        or len(raw) % RECORD_LENGTH
    ):
        raise RuntimeError("Invalid schedule format")

    records = [
        raw[i:i + RECORD_LENGTH]
        for i in range(0, len(raw), RECORD_LENGTH)
    ]

    for key in MANAGED:
        matches = [r for r in records if r[:8].lower() == key]

        if len(matches) != 1:
            raise RuntimeError(
                f"Expected exactly one schedule entry for {key}"
            )

        if matches[0][8] not in ("0", "1"):
            raise RuntimeError(f"Invalid enabled flag for {key}")

    return records


def get_mode(records):
    enabled = {
        r[:8].lower()
        for r in records
        if r[:8].lower() in MANAGED and r[8] == "1"
    }

    if enabled == REGULAR:
        return "regular"

    if enabled == VACATION:
        return "vacation"

    return "unknown"


def change_mode(records, mode):
    enabled = VACATION if mode == "vacation" else REGULAR
    updated = []

    for record in records:
        key = record[:8].lower()

        if key in MANAGED:
            flag = "1" if key in enabled else "0"
            record = record[:8] + flag + record[9:]

        updated.append(record)

    return "".join(updated)


def make_device(config, persistent=False):
    import tinytuya
    device = tinytuya.Device(
        config["id"], config["ip"], config["local_key"],
        "device22", version=3.3
    )
    device.set_socketTimeout(3)
    device.set_socketRetryLimit(1)
    if persistent:
        device.set_socketPersistent(True)
    return device


def send_local(config, dp, value):
    device = make_device(config)
    try:
        result = device.set_value(dp, value, nowait=True)
        if isinstance(result, dict) and "Err" in result:
            raise RuntimeError("Local command failed (error " + str(result["Err"]) + ")")
    finally:
        device.close()


def write_schedule(config, value):
    """Submit once, then wait for a matching full DP 207 report."""
    device = make_device(config, persistent=True)
    try:
        result = device.set_value(207, value, nowait=True)
        if isinstance(result, dict) and "Err" in result:
            raise RuntimeError("Schedule write failed (error " + str(result["Err"]) + ")")

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            result = device.receive()
            if not isinstance(result, dict):
                continue
            dps = result.get("dps", {})
            if "207" in dps:
                reported = dps["207"]
                if isinstance(reported, str) and reported.lower() == value.lower():
                    return
                raise RuntimeError("Schedule report did not match requested value")
            if "Err" in result:
                raise RuntimeError("Schedule confirmation failed (error " + str(result["Err"]) + ")")
        raise RuntimeError("No matching local schedule report received")
    finally:
        device.close()


class ScheduleCache:
    def __init__(self, directory, device_id):
        self.directory = directory
        self.path = directory / "schedule.json"
        self.device_id = device_id

    @contextlib.contextmanager
    def locked(self):
        # Directory must be provisioned for the Homebridge service account.
        fd = os.open(self.directory / "schedule.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def load(self):
        try:
            state = json.loads(self.path.read_text())
            if state.get("device_id") != self.device_id:
                return None
            parse_schedule(state["schedule"])
            return state
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
            return None

    def save(self, state):
        fd, name = tempfile.mkstemp(prefix=".schedule-", dir=self.directory)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(state, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, self.path)
            self.sync_directory()
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def sync_directory(self):
        fd = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def invalidate(self):
        self.path.unlink(missing_ok=True)
        self.sync_directory()

    def remember(self, schedule, source, now, cloud_attempt_at=None,
                 mode_cloud_attempt_at=None):
        parse_schedule(schedule)
        state = {
            "device_id": self.device_id,
            "schedule": schedule,
            "source": source,
            "updated_at": now,
            "cloud_attempt_at": cloud_attempt_at,
            "mode_cloud_attempt_at": mode_cloud_attempt_at
        }
        self.save(state)
        return state


def current_schedule(cache, config, now, read_cloud, force_cloud=False):
    state = cache.load()
    local_only = config.get("schedule_local_only") is True
    last_attempt = state.get("cloud_attempt_at") if state else None
    recent = isinstance(last_attempt, (float, int)) and 0 <= now - last_attempt < CLOUD_INTERVAL

    if not force_cloud and (local_only or recent):
        if state:
            return state
        raise RuntimeError("No valid schedule cache; initialize from a verified schedule")

    try:
        raw = read_cloud(config)
    except CloudUnavailable:
        if state and not force_cloud:
            state["cloud_attempt_at"] = now
            cache.save(state)
            return state
        raise
    except RuntimeError:
        cache.invalidate()
        raise

    # A malformed actual cloud schedule must not be silently replaced by a stale cache.
    try:
        return cache.remember(raw, "cloud", now, now)
    except RuntimeError:
        cache.invalidate()
        raise


def reconcile_mode(cache, config, state, now, read_cloud):
    """Optionally import only the cloud-observed mode, never schedule definitions."""
    interval = config.get("schedule_mode_reconcile_seconds", 0)
    if config.get("schedule_local_only") is not True:
        return state
    if type(interval) is not int or interval <= 0:
        return state
    last_attempt = state.get("mode_cloud_attempt_at")
    if isinstance(last_attempt, (int, float)) and 0 <= now - last_attempt < interval:
        return state

    # Throttle failed attempts too, even if the process stops during the query.
    state["mode_cloud_attempt_at"] = now
    cache.save(state)
    try:
        cloud_mode = get_mode(parse_schedule(read_cloud(config)))
    except Exception:
        # Cloud is optional. Never invalidate the local cache on a read failure.
        print("Optional cloud mode check failed; retaining cached mode", file=sys.stderr)
        return state

    if cloud_mode == "unknown":
        print("Cloud schedule has no recognized mode; retaining cached mode", file=sys.stderr)
        return state

    updated = change_mode(parse_schedule(state["schedule"]), cloud_mode)
    if updated != state["schedule"]:
        state.update(schedule=updated, source="cloud-mode", updated_at=now)
        cache.save(state)
    return state


def schedule_action(action, config, cache, read_cloud=read_cloud_schedule,
                    write=write_schedule, clock=time.time, input_stream=None):
    with cache.locked():
        now = clock()
        if action == "seed-schedule":
            raw = (input_stream if input_stream is not None else sys.stdin).read().strip()
            if get_mode(parse_schedule(raw)) == "unknown":
                raise RuntimeError("Seed must have a known regular or vacation mode")
            cache.remember(raw, "manual", now, None)
            print("Schedule cache initialized (no device write)")
            return

        if action == "refresh-schedule":
            state = current_schedule(cache, config, now, read_cloud, force_cloud=True)
            print("Schedule cache refreshed from cloud: " + get_mode(parse_schedule(state["schedule"])))
            return

        state = current_schedule(cache, config, now, read_cloud)
        if action == "sync":
            state = reconcile_mode(cache, config, state, now, read_cloud)
        original = state["schedule"]
        records = parse_schedule(original)
        current = get_mode(records)

        if action == "sync":
            if current == "unknown":
                raise RuntimeError("Mixed feeding schedule; retaining last known switch state")
            print(json.dumps({"On": current == "vacation"}))
            return

        mode = action.removeprefix("preview-")
        updated = change_mode(records, mode)

        if action.startswith("preview-"):
            print(f"Current mode: {current}")
            print(f"Requested mode: {mode}")
            print(f"Schedule source: {state['source']}")
            print(f"Total entries: {len(records)}")
            print(f"Unmanaged entries preserved: {len(records) - len(MANAGED)}")
            print("Preview only; no device changes made")
            return

        # Even a same-mode command writes the requested schedule: a cached mode
        # cannot prove the device has not been changed outside this script.
        # Invalidate before sending; an uncertain write must not be followed by
        # another write based on an outdated schedule.
        cache.invalidate()
        write(config, updated)
        confirmed_at = clock()
        # Allow cloud propagation before the next automatic reconciliation.
        cache.remember(updated, "local-report", confirmed_at, confirmed_at,
                       mode_cloud_attempt_at=confirmed_at)
        print(f"Verified schedule by local DP 207 report: {mode}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=[
        "check", "feed", "regular", "vacation", "sync",
        "preview-regular", "preview-vacation", "seed-schedule", "refresh-schedule"
    ])
    args = parser.parse_args()
    config = json.loads((ROOT / "device.json").read_text())

    if not all(config.get(k) for k in ("id", "local_key", "ip")):
        raise RuntimeError("Incomplete device configuration")
    if args.action == "check":
        print("Configuration OK")
    elif args.action == "feed":
        send_local(config, 201, 1)
        print("Dispense command submitted: 1 portion (unconfirmed)")
    else:
        schedule_action(args.action, config, ScheduleCache(STATE_DIR, config["id"]))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"Pet Feeder: {exc}")

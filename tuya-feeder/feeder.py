#!/opt/tuya-feeder/venv/bin/python

import argparse
import json
import re
import sys
import time
from pathlib import Path
import tinytuya

ROOT = Path("/opt/tuya-feeder")
CONFIG = Path("/var/lib/homebridge/config.json")

REGULAR = {"7f120001", "7f180001", "7f220001"}
VACATION = {"7f120002", "7f180002", "7f220002"}
MANAGED = REGULAR | VACATION
RECORD_LENGTH = 15

parser = argparse.ArgumentParser()
parser.add_argument("action", choices=[
    "check", "feed", "regular", "vacation", "sync",
    "preview-regular", "preview-vacation"
])
args = parser.parse_args()

config = json.loads((ROOT / "device.json").read_text())


def get_cloud():
    hb = json.loads(CONFIG.read_text())
    opts = next(
        p["options"] for p in hb["platforms"]
        if p["platform"] == "TuyaPlatform"
    )
    return tinytuya.Cloud(
        apiRegion="us",
        apiKey=opts["accessId"],
        apiSecret=opts["accessKey"],
        apiDeviceID=config["id"]
    )


def read_schedule(cloud):
    result = cloud.getstatus(config["id"])

    if not result.get("success"):
        raise RuntimeError("Unable to retrieve cloud status")

    for dp in result.get("result", []):
        if dp["code"] == "schedule":
            return dp["value"]

    raise RuntimeError("Schedule datapoint missing")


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


def send_local(dp, value):
    device = tinytuya.Device(
        config["id"],
        config["ip"],
        config["local_key"],
        "device22",
        version=3.3
    )

    device.set_socketTimeout(3)
    device.set_socketRetryLimit(1)

    try:
        result = device.set_value(dp, value, nowait=True)

        if isinstance(result, dict) and "Err" in result:
            raise RuntimeError(result.get("Error", "Local command failed"))
    finally:
        device.close()


def main():
    action = args.action

    if action == "check":
        assert all(config.get(k) for k in ("id", "local_key", "ip"))
        print("Configuration OK")
        return

    if action == "feed":
        send_local(201, 1)
        print("Dispense command submitted: 1 portion (unconfirmed)")
        return

    cloud = get_cloud()
    original = read_schedule(cloud)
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
        print(f"Total entries: {len(records)}")
        print(f"Unmanaged entries preserved: {len(records) - len(MANAGED)}")
        print("Preview only; no changes made")
        return

    if updated == original:
        print(f"Already in {mode} mode")
        return

    send_local(207, updated)

    for _ in range(3):
        time.sleep(2)
        if read_schedule(cloud).lower() == updated.lower():
            print(f"Verified schedule: {mode}")
            return

    raise RuntimeError("Schedule command sent but could not be verified")


try:
    main()
except Exception as exc:
    sys.exit(f"Pet Feeder: {exc}")

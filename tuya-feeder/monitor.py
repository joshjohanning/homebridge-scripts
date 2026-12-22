#!/opt/tuya-feeder/venv/bin/python

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import requests
import tinytuya

ROOT = Path("/opt/tuya-feeder")
STATE = Path("/var/lib/tuya-feeder-monitor/state.json")


def notify(title, message, priority="default"):
    response = requests.post(
        os.environ["NTFY_URL"],
        data=message.encode(),
        headers={
            "Title": title,
            "Priority": priority,
            "Tags": "cat"
        },
        timeout=10
    )
    response.raise_for_status()


def cloud_status():
    f = json.loads((ROOT / "device.json").read_text())
    hb = json.loads(Path("/var/lib/homebridge/config.json").read_text())
    opts = next(
        p["options"] for p in hb["platforms"]
        if p["platform"] == "TuyaPlatform"
    )

    c = tinytuya.Cloud(
        apiRegion="us",
        apiKey=opts["accessId"],
        apiSecret=opts["accessKey"],
        apiDeviceID=f["id"]
    )

    result = c.getconnectstatus(f["id"])

    if result is True:
        return "online"
    if result is False:
        return "offline"
    return "unknown"


def save(state):
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2))
    temporary.replace(STATE)


def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}

    config = json.loads((ROOT / "device.json").read_text())

    lan_online = subprocess.run(
        ["ping", "-c", "2", "-W", "2", config["ip"]],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8
    ).returncode == 0

    state["lan_failures"] = (
        0 if lan_online else state.get("lan_failures", 0) + 1
    )

    now = time.time()

    if now - state.get("last_cloud_check", 0) >= 900:
        state["last_cloud_check"] = now

        try:
            result = subprocess.check_output(
                [sys.executable, __file__, "--cloud"],
                stderr=subprocess.DEVNULL,
                timeout=25,
                text=True
            ).strip()

            if result not in ("online", "offline", "unknown"):
                result = "unknown"
        except Exception:
            result = "unknown"

        if result == state.get("cloud_candidate"):
            state["cloud_count"] = state.get("cloud_count", 0) + 1
        else:
            state["cloud_candidate"] = result
            state["cloud_count"] = 1

        if result == "online" or state["cloud_count"] >= 2:
            state["cloud_status"] = result

    cloud = state.get("cloud_status", "pending")

    if state["lan_failures"] >= 5:
        problem = "Feeder unreachable on the local network."
    elif cloud == "offline":
        problem = "Feeder disconnected from Tuya Cloud."
    elif cloud == "unknown":
        problem = "Unable to verify Tuya Cloud connectivity."
    else:
        problem = None

    save(state)

    if problem and not state.get("alerted"):
        notify("Pet Feeder - Warning", problem, "high")
        state["alerted"] = True

    elif (
        state.get("alerted")
        and state["lan_failures"] == 0
        and cloud == "online"
    ):
        notify(
            "Pet Feeder - Recovered",
            "Local and cloud connectivity restored."
        )
        state["alerted"] = False

    save(state)

    print(
        f"LAN failures: {state['lan_failures']}; "
        f"Cloud: {cloud}; "
        f"Alert active: {state.get('alerted', False)}"
    )


if __name__ == "__main__":
    if "--cloud" in sys.argv:
        try:
            print(cloud_status())
        except Exception:
            print("unknown")
    elif "--test" in sys.argv:
        notify("Pet Feeder - Test", "Feeder monitoring notification test.")
    else:
        main()

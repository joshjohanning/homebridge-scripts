#!/opt/tuya-feeder/venv/bin/python

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/opt/tuya-feeder")
STATE = Path("/var/lib/tuya-feeder-monitor/state.json")


def notify(title, message, priority="default"):
    import requests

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
    import tinytuya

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


LAN_FAILURE_LIMIT = 5
LAN_RECOVERY_LIMIT = 2
CLOUD_INTERVAL = 900


def migrate_state(state):
    """Preserve an outstanding alert from the previous monitor format."""
    if "alerted" in state:
        if state.pop("alerted"):
            # Old alerts did not store their cause or start time.
            if state.get("lan_failures", 0) >= LAN_FAILURE_LIMIT or state.get(
                "cloud_status"
            ) not in ("offline", "unknown"):
                state["lan_alerted"] = True
                state["lan_outage"] = True
            else:
                state["cloud_alerted"] = True
    state.setdefault("lan_alerted", False)
    state.setdefault("cloud_alerted", False)
    state.setdefault("lan_outage", state.get("lan_alerted", False))
    state.setdefault("lan_successes", 0)


def duration(since, now):
    if since is None:
        return " Outage duration unavailable."
    minutes = max(0, int((now - since) / 60))
    hours, minutes = divmod(minutes, 60)
    elapsed = f"{hours}h {minutes}m" if hours else f"{minutes}m"
    return f" Approximate observed connectivity issue: {elapsed}."


def check_cloud():
    try:
        result = subprocess.check_output(
            [sys.executable, __file__, "--cloud"],
            stderr=subprocess.DEVNULL,
            timeout=25,
            text=True
        ).strip()
        return result if result in ("online", "offline", "unknown") else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def run_check(state, lan_online, now, cloud_check, send, persist):
    """Update independent connection states; only clear alerts after delivery."""
    migrate_state(state)
    was_lan_outage = state["lan_outage"]
    if lan_online:
        state["lan_failures"] = 0
        state["lan_successes"] = min(LAN_RECOVERY_LIMIT, state["lan_successes"] + 1)
        if state["lan_successes"] >= LAN_RECOVERY_LIMIT:
            state["lan_outage"] = False
        if not state["lan_outage"] and not state["lan_alerted"]:
            state.pop("lan_problem_since", None)
    else:
        if not state.get("lan_failures") and not was_lan_outage and not state["lan_alerted"]:
            state["lan_problem_since"] = now
        state["lan_failures"] = state.get("lan_failures", 0) + 1
        state["lan_successes"] = 0
        if state["lan_failures"] >= LAN_FAILURE_LIMIT:
            state["lan_outage"] = True

    lan_recovered = was_lan_outage and not state["lan_outage"]
    # Normal 15-minute cloud polling, plus one fresh check on LAN recovery.
    if lan_recovered or now - state.get("last_cloud_check", 0) >= CLOUD_INTERVAL:
        result = cloud_check()
        if result not in ("online", "offline", "unknown"):
            result = "unknown"
        state["last_cloud_check"] = now
        previous = state.get("cloud_candidate")
        if result != "online" and previous in (None, "online") and not state["cloud_alerted"]:
            state["cloud_problem_since"] = now
        if result == previous:
            state["cloud_count"] = state.get("cloud_count", 0) + 1
        else:
            state["cloud_candidate"] = result
            state["cloud_count"] = 1

        if result == "online" or state["cloud_count"] >= 2:
            state["cloud_status"] = result
        if result == "online" and not state["cloud_alerted"]:
            state.pop("cloud_problem_since", None)

    cloud = state.get("cloud_status", "pending")
    cloud_candidate = state.get("cloud_candidate", "pending")
    persist(state)
    errors = []

    def deliver(channel, active, message):
        try:
            send(
                "Pet Feeder - Warning" if active else "Pet Feeder - Recovered",
                message,
                "high" if active else "default"
            )
        except Exception:
            # Do not log notification URLs or credentials from HTTP errors.
            errors.append(channel)
            return
        state[f"{channel}_alerted"] = active
        if not active:
            state.pop(f"{channel}_problem_since", None)
        persist(state)

    if state["lan_outage"] and not state["lan_alerted"]:
        deliver("lan", True, "Feeder unreachable on the local network.")
    elif state["lan_alerted"] and not state["lan_outage"] and state["lan_successes"] >= LAN_RECOVERY_LIMIT:
        deliver("lan", False, "Local network connectivity restored." +
                duration(state.get("lan_problem_since"), now))

    if cloud in ("offline", "unknown") and not state["cloud_alerted"]:
        message = ("Feeder disconnected from Tuya Cloud." if cloud == "offline"
                   else "Unable to verify Tuya Cloud connectivity.")
        deliver("cloud", True, message)
    elif state["cloud_alerted"] and cloud == "online" and cloud_candidate == "online":
        deliver("cloud", False, "Tuya Cloud connectivity restored." +
                duration(state.get("cloud_problem_since"), now))

    if errors:
        raise RuntimeError("Notification delivery failed: " + ", ".join(errors))


def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    config = json.loads((ROOT / "device.json").read_text())
    try:
        lan_online = subprocess.run(
            ["ping", "-c", "2", "-W", "2", config["ip"]],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8
        ).returncode == 0
    except subprocess.TimeoutExpired:
        lan_online = False

    run_check(state, lan_online, time.time(), check_cloud, notify, save)
    print(
        f"LAN failures: {state['lan_failures']}; "
        f"LAN successes: {state['lan_successes']}; "
        f"Cloud: {state.get('cloud_status', 'pending')}; "
        f"Cloud latest: {state.get('cloud_candidate', 'pending')}; "
        f"LAN alert: {state['lan_alerted']}; Cloud alert: {state['cloud_alerted']}"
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

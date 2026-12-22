#!/opt/tuya-feeder/venv/bin/python
"""Diagnostic only: observe LAN datapoints without writing device state."""

import json
import time
from datetime import datetime
from pathlib import Path
import tinytuya

c = json.loads(Path("/opt/tuya-feeder/device.json").read_text())
d = tinytuya.Device(
    c["id"], c["ip"], c["local_key"],
    "device22", version=3.3
)
d.set_socketPersistent(True)
d.set_socketTimeout(5)
d.set_socketRetryLimit(1)

try:
    print("Initial status:", d.status(), flush=True)
    print("Listening for local updates (Ctrl+C to stop)...")
    last_heartbeat = time.monotonic()
    while True:
        if time.monotonic() - last_heartbeat >= 10:
            d.heartbeat(nowait=True)
            last_heartbeat = time.monotonic()
        result = d.receive()
        if result is not None:
            print(datetime.now().isoformat(timespec="seconds"),
                  json.dumps(result), flush=True)
except KeyboardInterrupt:
    pass
finally:
    d.close()

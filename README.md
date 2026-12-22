# homebridge-scripts

Homebridge companion scripts and standalone utilities for Raspberry Pi and home automation.

## Projects

| Project | Purpose |
| --- | --- |
| [Windows PC power control](#windows-pc-power-control) | Wake-on-LAN, sleep, and preventing sleep via SSH and Windows scheduled tasks. |
| [Tuya pet feeder](tuya-feeder/README.md) | Local dispensing, regular/vacation schedules, LAN/cloud connectivity monitoring with ntfy, and datapoint diagnostics. |

Each project can be deployed independently. No single installation is required for the whole repository.

## Windows PC power control

These legacy scripts support [homebridge-cmdtriggerswitch](https://github.com/hans-1/homebridge-cmdtriggerswitch) and are kept at the repository root for compatibility with existing deployments.

- `wake.sh`: wake the PC and start DontSleep.
- `wol.sh`: send a Wake-on-LAN magic packet.
- `sleep.sh`: stop DontSleep and put the PC to sleep.
- `dontsleep.sh` / `dontsleep.bat`: start or stop DontSleep via SSH and a scheduled task.

References:

- [Wake-on-LAN example](https://stackoverflow.com/a/31588036/4270353)
- [DontSleep](https://www.softwareok.com/?seite=Microsoft/DontSleep)
- [Launching a GUI application via a Windows scheduled task](https://stackoverflow.com/a/70382385/4270353)
- [PsShutdown](https://learn.microsoft.com/en-us/sysinternals/downloads/psshutdown)

Place the Linux scripts together on the Raspberry Pi and adjust the Windows paths in the scripts and batch file to match your own installation. The examples assume `/home/pi/scripts`.

Stateful switch on command:

```sh
/home/pi/scripts/wake.sh xx:xx:xx:xx:xx:xx 192.168.50.xx 9 WINDOWS_USER
```

Off command:

```sh
/home/pi/scripts/sleep.sh WINDOWS_USER 192.168.50.xx
```

> [!NOTE]
> Homebridge invokes commands under its service account. Ensure that account has appropriate SSH access and an up-to-date known_hosts file. The legacy scripts use `StrictHostKeyChecking accept-new` to accept new host keys but reject changed keys.

## Tuya pet feeder

See the [feeder README](tuya-feeder/README.md) for setup, systemd units, Homebridge command examples, and the observed local Tuya protocol behavior.

Device credentials, notification URLs, and runtime data are managed outside the repository.

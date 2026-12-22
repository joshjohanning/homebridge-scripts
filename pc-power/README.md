# Windows PC power control

Scripts for controlling a Windows PC from Homebridge using Wake-on-LAN, SSH, and Windows scheduled tasks.

- `wake.sh`: wake the PC and start DontSleep.
- `wol.sh`: send a Wake-on-LAN magic packet.
- `sleep.sh`: stop DontSleep and put the PC to sleep.
- `dontsleep.sh` / `dontsleep.bat`: start or stop DontSleep via SSH and a scheduled task.

## Installation

Keep the four Linux shell scripts together on the Raspberry Pi. The examples below use `/home/pi/scripts/pc-power`. Install the scripts with executable permissions. The Pi needs Bash, GNU coreutils (including timeout and readlink), OpenSSH client, and a netcat implementation supporting UDP and broadcast.

On Windows, install DontSleep and PsShutdown, configure SSH access, and place `dontsleep.bat` at the Windows path referenced by `dontsleep.sh`. Adjust the Windows paths in the scripts and batch file to match your installation.

## Homebridge configuration

Configure the on/off commands in Homebridge Dummy (or another plugin capable of executing shell commands, such as [homebridge-cmdtriggerswitch](https://github.com/hans-1/homebridge-cmdtriggerswitch)).

On command:

```sh
/home/pi/scripts/pc-power/wake.sh xx:xx:xx:xx:xx:xx 192.168.50.xx 9 WINDOWS_USER
```

Off command:

```sh
/home/pi/scripts/pc-power/sleep.sh WINDOWS_USER 192.168.50.xx
```

> [!NOTE]
> Homebridge invokes commands under its service account. Ensure that account has appropriate SSH access and a known_hosts file. The scripts use `StrictHostKeyChecking accept-new` to accept new host keys but reject changed keys.

## Migrating an existing installation

The scripts previously lived at the repository root. If the Pi already has the scripts installed directly under `/home/pi/scripts`, copy the four shell scripts into `/home/pi/scripts/pc-power`, preserving permissions. Update the Homebridge commands to use the new paths, test wake and sleep, and only then remove the old copies. If your installation uses a different directory, adapt the example paths accordingly.

The Windows batch file's deployed location does not change. Keep `wake.sh`, `wol.sh`, and `dontsleep.sh` in the same directory because `wake.sh` resolves the other scripts relative to itself.

## References

- [Wake-on-LAN example](https://stackoverflow.com/a/31588036/4270353)
- [DontSleep](https://www.softwareok.com/?seite=Microsoft/DontSleep)
- [Launching a GUI application via a Windows scheduled task](https://stackoverflow.com/a/70382385/4270353)
- [PsShutdown](https://learn.microsoft.com/en-us/sysinternals/downloads/psshutdown)

# Govee thermometer logging on reproiner

reproiner logs temperature and humidity in the MRI suite from a Govee H5072
thermometer, using [GoveeBTTempLogger](https://github.com/wcbonner/GoveeBTTempLogger)
with a TP-Link UB500 (RTL8761BU, `2357:0604`) Bluetooth USB dongle.

## Known problem

The dongle periodically stops working while `goveebttemplogger.service` keeps
reporting `active (running)`, so nothing is logged and nothing complains.
Symptoms:

- no new rows in `/var/log/goveebttemplogger/gvh-*.txt`;
- `StartDiscovery: Error: Operation already in progress` and
  `SetPowered: false Error: Authentication Failed` in the logger's journal
  (both are really command timeouts);
- `hciN: command 0x2042 tx timeout` in `dmesg`.

Manual fix: `systemctl stop goveebttemplogger; usbreset 2357:0604;
systemctl restart bluetooth; systemctl start goveebttemplogger`.
Toggling `/sys/bus/usb/devices/<port>/authorized` is sometimes not enough.

## Files

| File                                | Install to                  | Purpose                                                              |
| ----------------------------------- | --------------------------- | -------------------------------------------------------------------- |
| `govee-watchdog`                    | `/usr/local/sbin/`          | Resets the dongle and emails if no reading for 60 minutes            |
| `govee-watchdog.service`, `.timer`  | `/etc/systemd/system/`      | Run the watchdog every 10 minutes                                    |
| `50-tplink-bt-no-autosuspend.rules` | `/etc/udev/rules.d/`        | Disables USB autosuspend for the dongle (suspected cause, under test) |

## Install

From a checkout of this repository, as root:

```bash
install -m 755 tools/govee/govee-watchdog /usr/local/sbin/ && install -m 644 tools/govee/govee-watchdog.service tools/govee/govee-watchdog.timer /etc/systemd/system/ && install -m 644 tools/govee/50-tplink-bt-no-autosuspend.rules /etc/udev/rules.d/ && udevadm control --reload && systemctl daemon-reload && systemctl enable --now govee-watchdog.timer
```

Email goes to `root` via `sendmail`, so the host needs working outgoing mail
and an alias for `root`. Settings (`MAXAGE_MIN`, `MAILTO`, `USBID`, `LOGDIR`)
can be changed with `systemctl edit govee-watchdog.service`, for example:

```ini
[Service]
Environment=MAILTO=someone@example.org
```

Results are in `journalctl -u govee-watchdog`.

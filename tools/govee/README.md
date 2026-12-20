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

| File                                | Install to                                                           | Purpose                                                               |
| ----------------------------------- | -------------------------------------------------------------------- | --------------------------------------------------------------------- |
| `govee-watchdog`                    | `/usr/local/sbin/`                                                   | Resets the dongle and emails if no reading for 60 minutes             |
| `govee-watchdog.service`, `.timer`  | `/etc/systemd/system/`                                               | Run the watchdog every 10 minutes                                     |
| `50-tplink-bt-no-autosuspend.rules` | `/etc/udev/rules.d/`                                                 | Disables USB autosuspend for the dongle (suspected cause, under test) |
| `goveebt`                           | `/usr/local/share/munin/plugins/`, linked from `/etc/munin/plugins/` | Munin plugin: temperature, humidity and battery graphs                |
| `munin-goveebt.conf`                | `/etc/munin/plugin-conf.d/goveebt`                                   | Settings for the munin plugin                                         |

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

## Munin graphs

`goveebt` is a [munin](https://munin-monitoring.org/) plugin that draws three
graphs in the `sensors` category: temperature, relative humidity and battery,
with one line per thermometer found in the logs.  Each poll sends the last
day's readings (at most one per 5 minutes) with their own timestamps, so polls
the munin master missed are filled in later.  The graphs keep 5-minute
resolution for 400 days.

With `env.since` set, the plugin sends all readings from that date.  When the
master creates the graphs' RRD files, it starts them at the first reading it
receives, so the existing logs become part of the graphs.  This only works
while those RRD files do not exist yet: the master ignores readings older
than what it has already stored.  Running `munin-run goveebt` by hand does
not use anything up.

On the node, as root, from a checkout of this repository:

```bash
install -D -m 755 tools/govee/goveebt /usr/local/share/munin/plugins/goveebt && ln -sf /usr/local/share/munin/plugins/goveebt /etc/munin/plugins/goveebt && install -m 644 tools/govee/munin-goveebt.conf /etc/munin/plugin-conf.d/goveebt && munin-run goveebt config | head -8 && munin-run goveebt | tail -3 && systemctl restart munin-node
```

On the munin master, after the first poll the RRD files are
`/var/lib/munin/<group>/<node>-goveebt_*.rrd`.  If they were created
without the history (for example, by a poll made before `env.since` was set),
delete them there; the next poll creates them again from `env.since` on.
Once the graphs show the history, remove `env.since` from
`/etc/munin/plugin-conf.d/goveebt` on the node and restart `munin-node`.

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

| File                               | Install to                                                           | Purpose                                                                        |
| ---------------------------------- | -------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `govee-watchdog`                   | `/usr/local/sbin/`                                                   | Resets the dongle and emails if no reading for 60 minutes                      |
| `govee-watchdog.service`, `.timer` | `/etc/systemd/system/`                                               | Run the watchdog every 10 minutes                                              |
| `btusb-no-autosuspend.conf`        | `/etc/modprobe.d/`                                                   | Keeps USB autosuspend off for Bluetooth adapters (suspected cause, under test) |
| `goveebt`                          | `/usr/local/share/munin/plugins/`, linked from `/etc/munin/plugins/` | Munin plugin: temperature, humidity and battery graphs                         |
| `munin-goveebt.conf`               | `/etc/munin/plugin-conf.d/goveebt`                                   | Settings for the munin plugin                                                  |

The watchdog needs `usbutils` (`usbreset`), `bluez` (`hciconfig`) and a mail
transport agent providing `sendmail`.

## Install

From a checkout of this repository, as root (the `rm` removes a udev rule
used by earlier versions):

```bash
install -m 755 tools/govee/govee-watchdog /usr/local/sbin/ && install -m 644 tools/govee/govee-watchdog.service tools/govee/govee-watchdog.timer /etc/systemd/system/ && install -m 644 tools/govee/btusb-no-autosuspend.conf /etc/modprobe.d/ && rm -f /etc/udev/rules.d/50-tplink-bt-no-autosuspend.rules && systemctl daemon-reload && systemctl enable --now govee-watchdog.timer && etckeeper commit "govee-watchdog, btusb autosuspend off"
```

The modprobe option applies when btusb next binds the dongle.  To turn
autosuspend off now for the dongle that is plugged in, and show the result
(`on`):

```bash
echo N > /sys/module/btusb/parameters/enable_autosuspend && for d in /sys/bus/usb/devices/*; do [ "$(cat $d/idVendor 2>/dev/null):$(cat $d/idProduct 2>/dev/null)" = 2357:0604 ] && echo on > $d/power/control && echo "$d: $(cat $d/power/control)"; done
```

If it prints nothing, the dongle is not plugged in.

Email goes to `root` via `sendmail`, so the host needs working outgoing mail
and an alias for `root`.  Settings, with their defaults:

- `MAXAGE_MIN=60`: minutes without a reading before resetting, and the
  shortest time between two resets;
- `MAILTO=root`;
- `USBID=2357:0604`: the dongle, as `lsusb` shows it;
- `LOGDIR=/var/log/goveebttemplogger`;
- `STATE=/var/lib/govee-watchdog.last-reset`: when the last reset was done.

Change them with `systemctl edit govee-watchdog.service`, for example:

```ini
[Service]
Environment=MAILTO=someone@example.org
```

Results are in `journalctl -u govee-watchdog`.  A run in which a step of the
reset failed ends as failed (`systemctl --failed`), and the email subject says
which step.

To test a reset now, regardless of the logs, run the command below.  It
really stops and starts the logger, resets the dongle and sends the email.
The last part should print the dongle's `power/control` as `on`:

```bash
MAXAGE_MIN=0 STATE=/tmp/govee-wd-test /usr/local/sbin/govee-watchdog; rm -f /tmp/govee-wd-test; for d in /sys/bus/usb/devices/*; do [ "$(cat $d/idVendor 2>/dev/null):$(cat $d/idProduct 2>/dev/null)" = 2357:0604 ] && echo "$d: $(cat $d/power/control)"; done
```

## Munin graphs

`goveebt` is a [munin](https://munin-monitoring.org/) plugin that draws three
graphs in the `sensors` category: temperature, relative humidity and battery,
with one line per thermometer found in the logs.  To retire a thermometer,
move its log files out of the log directory.  Each poll sends the last
day's readings (at most one per 5 minutes) with their own timestamps, so polls
the munin master missed are filled in later.  The master keeps only readings
newer than the newest it has, so rows that a history download adds later
with older times do not reach the graphs.  The graphs keep 5-minute
resolution for 400 days.

With `env.since` set, the plugin sends all readings from that date.  When the
master creates the graphs' RRD files, it starts them at the first reading it
receives, so the existing logs become part of the graphs.  This works only
the first time the master receives this plugin's data; see below to start
over.  Running `munin-run goveebt` by hand does not affect the master.

On the node, as root, from a checkout of this repository.  `grep -c` prints
how many readings the plugin would send and stops the chain if there are
none (for example, if user `nobody` cannot read the logs; munin-node logs
a message for each file it cannot read):

```bash
install -D -m 755 tools/govee/goveebt /usr/local/share/munin/plugins/goveebt && ln -sf /usr/local/share/munin/plugins/goveebt /etc/munin/plugins/goveebt && install -m 644 tools/govee/munin-goveebt.conf /etc/munin/plugin-conf.d/goveebt && munin-run goveebt config | grep -c '\.label' && munin-run goveebt | grep -c '\.value' && systemctl restart munin-node && etckeeper commit "munin: goveebt plugin"
```

With `env.since`, the first poll can take a while; `time munin-run goveebt
>/dev/null` should report a few seconds at most, since the master allows 180
seconds for all plugins of a node together.

Once the graphs show the history, remove `env.since` from
`/etc/munin/plugin-conf.d/goveebt` on the node and restart `munin-node`.

To start over, if the graphs were created without the history (for example,
by a poll made before `env.since` was set): on the munin master, delete the
plugin's RRD files and the node's state file, while no `munin-update` is
running.  The state file holds the newest value stored for each field, and
the master drops anything older than that even into new RRD files.  A
`munin-update` that is running when you delete it writes it back when it
ends, so run this a few minutes after one of the 5-minute marks at which
munin's cron job starts.  Deleting the state file also resets that state for
the node's other plugins, which costs at most one poll of their limit checks.
With `<group>` and `<node>` as in `munin.conf`:

```bash
if pgrep -x munin-update >/dev/null; then echo "munin-update is running; retry in a minute"; else rm -v /var/lib/munin/<group>/<node>-goveebt_*.rrd /var/lib/munin/state-<group>-<node>.storable; fi
```

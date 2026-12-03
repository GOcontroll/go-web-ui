# go-web-ui

Web-based configuration UI for GOcontroll Moduline controllers.

## Description

`go-web-ui` provides a browser-accessible interface to configure and monitor GOcontroll Moduline controllers. It allows users to:

- View general system information and controller status
- Configure network interfaces (Ethernet, WiFi, WWAN)
- Manage and control systemd services
- Read and clear diagnostic trouble codes (DTCs)
- Configure Simulink model parameters

The web server listens on port 5000 by default and is secured with a passkey.

## Login protection

Every failed login waits one second before it is answered. After five failed
attempts from the same address, that address is locked out for 60 seconds; every
further failure doubles the lockout, up to 15 minutes. While locked out the login
answers `429` without checking the passkey. A successful login clears the address,
and failures older than an hour are forgotten. Failed attempts and lockouts are
logged (journal and `/var/log/go_webui.log`). Behind the Cloudflare tunnel all
clients share `127.0.0.1`, which is protected by Cloudflare Access.

A new passkey set in the UI must have at least 8 characters and may not be the
factory default `Moduline`.

## Configuration

The configuration file is located at `/etc/go_webui.conf`. It is created from
`/usr/share/go-web-ui/go_webui.conf` on the first install and is **kept on every
upgrade**; it is readable by root only (mode 600). `apt purge go-web-ui` removes it.
Up to v2.2.2 the file was part of the package and every upgrade overwrote it,
setting the passkey back to `Moduline`.

```ini
# IP the server listens on
ip=0.0.0.0
# Port the server listens on
port=5000
# SHA256 hash of the passkey (default: "Moduline")
pass_hash=70ee82b31794ab8fc317d80b7d20eef00f64a97459e3edd74adacafcc6bfd9be
# Comma-separated list of services not allowed to be controlled via the UI
service_blacklist=
# Generate a new SSL certificate/key on startup
ssl_gen=false
# Path to SSL key (ignored if ssl_gen=true)
ssl_key=
# Path to SSL certificate (ignored if ssl_gen=true)
ssl_cert=
```

## Development

Set up a virtual environment and install in editable mode:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install --editable ".[dev]"
go-web-ui --passkey test
```

## Changelog

### v2.2.3
Security fixes from the penetration test of the Moduline L4 (NHL Stenden, October 2026).
- Package: `/etc/go_webui.conf` is no longer a file of the package, so an upgrade
  no longer overwrites it and no longer puts the passkey back to `Moduline`. The
  default lives in `/usr/share/go-web-ui/go_webui.conf`; `postinst` creates
  `/etc/go_webui.conf` from it only when it is missing. On the upgrade from v2.2.2
  or older, `preinst` keeps the existing file aside, because dpkg removes it as an
  obsolete package file, and `postinst` puts it back. The file is now mode 600
  (was 644); `purge` removes it.
- Login: brute-force protection (see *Login protection*): one second delay per
  failed attempt, lockout per address after five failures (60 s, doubling up to
  15 min, `429`), logging of failed attempts, constant-time comparison of the hash.
- Changing the passkey: at least 8 characters (the page and the server), the
  factory default is refused, and a save error is reported instead of an
  unhandled exception (`except A or B` caught only the first).
- Writing `/etc/go_webui.conf` keeps every line: `service_blacklist`, comments and
  unknown keys were dropped on a passkey change. The file is written atomically
  with mode 600.

### v2.2.2
- Package: `go-web-ui.service` is enabled on a first install only. An upgrade
  keeps the state the service had, so a disabled web UI stays disabled; only a
  running one is restarted. `apt remove` no longer disables the service, so a
  reinstall comes back in the same state; `purge` removes the enable links.

### v2.2.1
- Modules page: the latest-firmware manifest is fetched from
  `firmware.gocontroll.tech` first, with `firmware.gocontroll.com` as fallback
  (both serve the same R2 bucket; `MANIFEST_URLS` in `handlers/modules.py`).
  Was `firmware.gocontroll.com` only. The summary line no longer names a host.

### v2.2.0
- Modules page now shows a per-slot "Driver" toggle in the Configuration tab.
  When off, `go-hardware-driver` (>=0.2.0) leaves the module completely
  untouched — no reset, no bootloader skip, no init, no cyclic I/O. Useful
  when an external application wants to drive the module itself.
- Added IR Communication Module (article 203003) configuration support:
  J2799 protocol / IR emitter / RS pad selection, tank volume, receptacle
  class, CAN-bitrate + functional-safety toggle, shared PWM frequency, and
  two power-output channels with peak-and-hold parameters. Renames the
  display label from "Anleg IR Module" to "IR Communication Module"
  (Anleg is the integration use-case, not the module's own name).

### v1.3.0
- Initial release on apt.gocontroll.com

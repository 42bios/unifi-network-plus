# UniFi Network+

[![CI](https://github.com/42bios/unifi-network-plus/actions/workflows/ci.yml/badge.svg)](https://github.com/42bios/unifi-network-plus/actions/workflows/ci.yml)
[![HACS Validate](https://github.com/42bios/unifi-network-plus/actions/workflows/hacs-validate.yml/badge.svg)](https://github.com/42bios/unifi-network-plus/actions/workflows/hacs-validate.yml)
[![Hassfest](https://github.com/42bios/unifi-network-plus/actions/workflows/hassfest.yml/badge.svg)](https://github.com/42bios/unifi-network-plus/actions/workflows/hassfest.yml)
[![HACS Default](https://img.shields.io/badge/HACS-Default-blue.svg)](https://github.com/hacs/integration)
[![GitHub release](https://img.shields.io/github/v/release/42bios/unifi-network-plus?color=blue)](https://github.com/42bios/unifi-network-plus/releases)

**More insight and control for your UniFi network in Home Assistant.**
Monitor devices, clients, ports, PoE and WAN performance, with additional sensors and controls through a direct connection to your local UniFi controller.

<img src="custom_components/unifi_network_plus/brand/logo.png" alt="UniFi Network Plus logo" width="160">

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=42bios&repository=unifi-network-plus&category=integration)

> **Disclaimer:** This is an unofficial, community-maintained integration and is not
> affiliated with, endorsed by, or supported by Ubiquiti Inc. UniFi and
> related product names, logos, and brands are property of Ubiquiti Inc.
> and are used here for identification purposes only.

**About 1,070 entities** on the author's setup (9 UniFi devices, ~100 clients;
core `unifi` had 281 in the same environment when first measured - mostly per-client/per-port
entities, most disabled by default so a fresh install stays uncluttered):

- **Stats**: WAN throughput/latency/ISP/availability/speedtest, top
  clients by traffic (VLAN, signal, CCQ, SSID, channel), network-wide
  AP/switch/guest/IoT counts.
- **Per device** (AP/switch/gateway, each its own HA device): CPU/memory/
  client-count/satisfaction/anomalies/overheating, gateway temperature/
  storage, switch PoE draw/active-port-count, Firmware `update` entity.
- **Per port** (disabled by default, both switches and gateways): link
  speed/media type/network, PoE power, PoE standard (PoE/PoE+/PoE++),
  live down/upload.
- **Diagnostics**: realtime-connection and account-permission sensors,
  the latter gating every control entity below.
- **Control** (write ops, see Setup for permissions): locate/LED/PoE/
  port-enable switches, block-client, restart/reconnect buttons,
  Wake-on-LAN through the gateway (button + `unifi_network_plus.wake_on_lan` action, Network 11.1+).
- **Presence**: a `device_tracker` per client the controller has *ever*
  seen (not just currently connected), `home`/`not_home`.

New devices/clients are picked up automatically on the next poll, no
restart needed.

**Verified against a live UniFi OS console** (Cloud Key Gen2 Plus, Network 10.6 and 11.0) - see "What
was verified" below for exactly what that covered and what's still
best-effort on other controller models/versions.

## Contents

- [Why this exists](#why-this-exists)
- [Feature comparison vs. core `unifi`](#feature-comparison-vs-core-unifi)
- [How it works](#how-it-works)
- [Real bugs found (and fixed) against a live controller](#real-bugs-found-and-fixed-against-a-live-controller)
- [Sensors](#sensors)
- [Polling frequency - is this "live"?](#polling-frequency---is-this-live)
- [Auto-discovery of new devices](#auto-discovery-of-new-devices)
- [What was verified vs. what still needs checking on your controller](#what-was-verified-vs-what-still-needs-checking-on-your-controller)
- [Installation](#installation)
- [Setup](#setup)
- [Preparing for a controller upgrade](#preparing-for-a-controller-upgrade)
- [Repository layout](#repository-layout)
- [Development / running tests](#development-running-tests)
- [Roadmap toward feature parity](#roadmap-toward-feature-parity)
- [On UniFi's official REST API (developer.ui.com)](#on-unifis-official-rest-api-developeruicom)
- [Bundled automation blueprints](#bundled-automation-blueprints)
- [Support](#support)
- [License](#license)

## Why this exists

Home Assistant custom integration that talks **directly** to a local
Ubiquiti UniFi Network Controller / UniFi OS console. Started as a
companion to the core `unifi` integration (extra stats it doesn't expose);
the goal going forward is closing the remaining gap to become a complete
replacement, not just a "+" add-on - see [Roadmap toward feature
parity](#roadmap-toward-feature-parity).

The core `unifi` integration is great for device presence and basic
device health, but it does not map several of the numbers the UniFi
Network application itself shows on its dashboard:

- WAN throughput history (the "Internet Activity" download/upload graph)
- Average WAN latency and the controller's own WAN availability monitor
- ISP name
- Top clients ranked by traffic volume
- Per-AP-radio channel utilization and TX retries
- Monthly WAN data usage

This was confirmed by searching Home Assistant's entity registry for an
existing `unifi` config entry (281 entities) - none of the above exist as
entities, not even disabled ones. The core integration simply does not
fetch or map that data.

## Feature comparison vs. core `unifi`

Read directly from core's own source (`homeassistant/components/unifi/`)
in the same Home Assistant install this integration was tested against,
not guessed or taken from marketing copy. ✅ = has it, ❌ = doesn't, only
one of the two columns is filled in per row (core's own strengths are
listed honestly, not omitted).

| Area | This integration | core `unifi` |
|---|---|---|
| WAN throughput (down/up Mbps), ISP name, WAN Availability %, WAN2, WAN Drops, monthly usage | ✅ | ❌ - only WAN latency |
| Top Clients ranked list (traffic, CCQ, SSID, channel, VLAN/network, uptime) | ✅ | ❌ |
| Device Satisfaction score, Anomalies count, Overheating status | ✅ | ❌ |
| Per-radio channel utilization / TX retries | ✅ | ❌ |
| Per-port media type (copper/fibre/DAC), "what's connected" (name/mac/ip), live throughput on **both switches and gateways** | ✅ | Partial - port bandwidth/link-speed sensors exist, but switch-only, no media type or "what's connected" |
| Individual per-client persistent bandwidth RX/TX sensor, wired client link speed | ❌ - in the Top Clients attribute list, not its own entity | ✅ |
| Client presence (`device_tracker`) | ✅ - one entity per client the controller has **ever** seen (`rest/user`, confirmed 90 vs. a handful online) | Partial - core doesn't call this endpoint at all, so it only tracks clients from its own active/recent pool |
| Account permission awareness (proactively marks control entities unavailable) | ✅ | ❌ |
| Realtime WebSocket-triggered refresh (on top of normal polling) | ✅ | Uses WebSocket events as its primary data source instead of polling - a different architecture, not directly comparable |
| Locate (blink LED, momentary) | ✅ | ❌ |
| Device LED persistent on/off | ✅ (on/off only) | ✅, as a `light` entity with brightness/color |
| Restart device | ✅ (soft only) | ✅ (soft only) |
| PoE port on/off (persistent) | ✅ | ✅ |
| PoE port power-cycle (momentary) | ✅ | ✅ |
| WLAN (SSID) enable/disable | ✅ | ✅ |
| Port link enable/disable | ✅ | ✅ |
| Block/unblock client | ✅ | ✅ |
| Reconnect (kick) client | ✅ | ❌ |
| Wake-on-LAN via the gateway (across VLANs) | ✅ (Network 11.1+) | ❌ |
| Firmware update - detect | ✅ | ✅ |
| Firmware update - **install** | ❌ - deliberately deferred, see [Roadmap](#roadmap-toward-feature-parity) | ✅ |
| WLAN (SSID) enable/disable, regenerate password | ❌ - deferred, see Roadmap | ✅ |
| Firewall policies, Policy Engine rules, DPI restrictions, port forwarding, traffic rules/routes | ❌ - out of scope so far | ✅ |
| UniFi smart plug (outlet) control/metering, SmartPower AC budget/consumption | ❌ - not tested against this hardware | ✅ |
| Bundled automation Blueprints | ✅ (3, optional, not enabled by default) | ❌ |

Short version: this integration goes deep on **statistics and
diagnostics** core doesn't expose at all; core is further ahead on
**site-wide network configuration** (firewall, DPI, traffic policy, VPN,
smart plugs) - a larger scope this integration hasn't taken on.
Complement, not a strict superset, in either direction.

## How it works

- Authenticates locally (no cloud account): `POST /api/auth/login` on
  UniFi OS consoles (UDM/UDM-Pro/UDR/Cloud Key Gen2+), `POST /api/login`
  on classic controllers/Cloud Key Gen1. The CSRF token UniFi OS returns
  is sent back on **every** request, not just state-changing ones - see
  the bugs section for why.
- Reads `stat/sta` (clients), `stat/device` (APs/switches/gateways +
  per-radio stats), `stat/health` (subsystem/WAN status), and
  `stat/report/{5minutes,hourly,daily}.gw` (WAN history), scoped under
  `/api/s/<site>/...` (classic) or `/proxy/network/api/s/<site>/...`
  (UniFi OS).
- Polls on a `DataUpdateCoordinator` (default 60s, configurable), one HA
  device per physical UniFi device. Historical charts come free from
  HA's own Recorder/History.

### Why not just use `aiounifi`?

`aiounifi` (used internally by core `unifi`) was reviewed as a base - a
good reference for auth/CSRF and endpoint paths, cross-checked alongside
`Art-of-WiFi/UniFi-API-client` while building `api.py` - but its object
model is built entirely around its own typed client/device/event
abstractions. Reaching into raw `stat/report`/`stat/health`/radio-table
data through it would mean fighting that model as much as using it, so
this integration uses a small, dependency-free (`aiohttp` only) client
instead.

## Real bugs found (and fixed) against a live controller

These surfaced during live testing against a real UniFi OS controller -
recorded here because they're the kind of thing that's easy to
reintroduce. #1-3 have a regression test in `tests/test_api.py`; #4-6 are
Home Assistant framework behaviors (threading rules, entity-base-class
property overrides) that only show up against a real running HA instance.

| # | Bug | Fix |
|---|---|---|
| 1 | aiohttp's default `CookieJar` silently drops cookies for bare-IP hosts (RFC 6265) - login looked like a 200 success but the `TOKEN` cookie was never stored, so every following request 401'd. | `cookie_jar=aiohttp.CookieJar(unsafe=True)` in `config_flow.py`/`__init__.py`. |
| 2 | This controller's reverse proxy rejected plain-GET endpoints (`stat/sta`) with 401 unless `X-CSRF-Token` was present - most reference clients only send it on state-changing requests. | Send the header on every request once a token exists, regardless of method. |
| 3 | `stat/report/*.gw` POSTed with an empty body returns HTTP 200 with `data: []` - looks successful, silently returns nothing. | Always send explicit `attrs` + a `start`/`end` window. |
| 4 | `async_track_time_interval` callbacks default to the executor thread pool, not the event loop - crashed the loop-only `async_write_ha_state()` call every 10s. | Decorate the callback with `@homeassistant.core.callback`. |
| 5 | `ScannerEntity.entity_registry_enabled_default` is a `@property` that shadows `_attr_entity_registry_enabled_default` - every `device_tracker` came up disabled. | Override the property itself in `UniFiClientTracker`. |
| 6 | `_attr_has_entity_name = True` on an entity whose `device_info` is forced to `None` produced a duplicated name (`"X  X"`). | Remove `_attr_has_entity_name` - no device to compose with anyway. |

A seventh thing was a wrong assumption, not a bug: `wan-rx_bytes`/`wan-tx_bytes`
are **per-bucket totals**, not a running counter - Mbps is
`bytes * 8 / bucket_seconds`, not a delta between samples.

## Sensors

All entries below are confirmed against a live UniFi OS controller
unless noted. Per-device and per-radio sensors are created dynamically -
the counts shown are for the test setup (5 APs, 4 switches, 1 gateway).

### Controller-wide

| Sensor | Source | Notes |
|---|---|---|
| WAN Download / WAN Upload | `stat/report/5minutes.gw`, latest complete bucket; falls back to `stat/health` `{rx,tx}_bytes-r` live rates when the reports are empty (Network 11) | Mbps |
| WAN Latency | `stat/health` → `uptime_stats.WAN.latency_average` | ms (the report endpoint carries no latency field on the tested controller) |
| WAN Packet Loss | `stat/report/5minutes.gw` | %; **not confirmed** - no matching field found in the live response tested against, see below |
| WAN Availability | `stat/health` → `uptime_stats.WAN.availability` | %; the controller's own rolling ping/DNS-monitor success rate |
| WAN2 Availability | `stat/health` → `uptime_stats.WAN2.availability` | %; secondary/failover WAN, same rolling monitor. Goes **unavailable** (not 0%) when the controller has no WAN2 monitor entry at all, which is the common single-WAN case |
| Active WAN | `stat/device` (gateway) → `wan1.is_uplink` / `wan2.is_uplink` | Text (`WAN` / `WAN2`): which WAN currently carries the traffic, so a failover shows up as a state change. Only created once a gateway reports it |
| WAN Drops | `stat/health` → `www.drops` | count |
| ISP Name | `stat/health` → `www.isp_name` | |
| WAN IP Address | `stat/health` → `wan.wan_ip` | Text: the public IP of the gateway's active WAN connection (diagnostic). Unavailable while the controller reports no WAN IP. Redacted in downloaded diagnostics |
| Speedtest Download / Upload / Ping | `stat/health` → `www.xput_down` / `xput_up` / `speedtest_ping` | the controller's own periodic/manual "ISP Speed Test" result - **not a continuous live measurement**, reads 0 between runs |
| Speedtest Last Run | `stat/health` → `www.speedtest_lastrun` | timestamp; use this to judge how stale the speedtest numbers above are |
| Connected Access Points | `stat/health` → `wlan.num_ap` | |
| Switches | `stat/health` → `lan.num_sw` | |
| Guest Clients / IoT Clients | `stat/health` → `wlan`+`lan`.`num_guest`/`num_iot`, summed | |
| Monthly Data Usage | `stat/report/daily.gw`, summed for the current calendar month; on Network 11 (whose reports are empty) accumulated from the gateway's `wan1`/`wan2` byte counters instead | GB, with download/upload as attributes. Counter mode starts counting when the integration first sees the gateway (earlier traffic isn't recoverable), survives HA restarts and gateway reboots, and starts over each month |
| Top Clients | `stat/sta`, ranked by `rx_bytes + tx_bytes` | state = busiest client name, full ranked list (configurable count) as an attribute, including each client's signal (dBm), CCQ (UniFi's own 0-1000 connection-quality score), SSID and channel for wireless clients, and network name/VLAN ID for all clients |
| Connected Clients | `stat/sta` | count |

### Per physical device (its own Home Assistant device entry)

| Sensor | Source | Applies to |
|---|---|---|
| CPU / Memory | `stat/device` → `system-stats.{cpu,mem}` | all types |
| Clients | `stat/device` → `num_sta` | all types |
| Satisfaction | `stat/device` → `satisfaction` | APs, switches, and all-in-one `udm` gateways such as the Dream Router / Dream Machine family (UniFi's own network-experience score; `-1` = "no data yet", surfaced as unavailable rather than a fake -1%) |
| CPU Temperature | `stat/device` → `temperatures[type=cpu]` | gateway |
| Storage | `stat/device` → `storage[0]` | gateway |
| PoE Power | `stat/device` → `port_table[].poe_power`, summed | switches |
| Active Ports | `stat/device` → `port_table[].up`, counted | switches |
| Anomalies | `stat/device` → `anomalies` | all types; `-1` = "no data yet", surfaced as unavailable, same convention as Satisfaction |
| Uplink | `stat/device` → `uplink.uplink_device_name` (Network 11: also `parent_device.name`) | APs and switches only; state is the upstream device's name, attribute `port` is the port on it. Unavailable when the controller doesn't report a parent |
| Overheating (`binary_sensor`) | `stat/device` → `overheating` | all types; seen as `null` (not `false`) on every AP tested against, so it goes **unavailable** rather than assuming "not overheating" - switches/gateway reported a real `true`/`false` |
| Firmware (`update` entity) | `stat/device` → `version`/`upgradable`/`upgrade_to_firmware` | all types; **read-only** - see below |

### Per AP radio (2.4/5/6GHz, grouped under that AP's device)

| Sensor | Source |
|---|---|
| Channel Utilization | `stat/device` → `radio_table_stats[].cu_total` |
| TX Retries | `stat/device` → `radio_table_stats[].tx_retries` and `tx_packets`, as the share of transmit attempts since the previous poll that were retries: `Δ tx_retries / (Δ tx_packets + Δ tx_retries)`, in %. Both fields are frame counters since the AP booted, so the change between two polls is used rather than the lifetime totals. If either counter goes backwards (the AP restarted), the current values count as the change since the restart. The raw counter totals are exposed as the `tx_retries` and `tx_packets` attributes. Unavailable on the first poll after Home Assistant starts, when a counter is missing, or when the radio sent nothing since the previous poll |

### Per port (grouped under that device's own entry, **disabled by default**)

Applies to **both switches and gateways** (confirmed on a UXG-PRO's
WAN/WAN2/LAN/SFP+ ports; gateway ports just aren't PoE sources, so PoE
Power there reads `None`).

| Sensor | Source |
|---|---|
| Link Speed | `stat/device` → `port_table[].speed`, with media type (`GE`/`SFP+`/...) and network (`wan`/`wan2`/`lan`) as attributes |
| PoE Power | `stat/device` → `port_table[].poe_power` |
| PoE Standard | `stat/device` → `port_table[].poe_class` (negotiated 802.3 class → PoE / PoE+ / PoE++, the standard the device *requires*; unavailable while nothing is powered); attributes: class, standards the port supports (`poe_caps` bitmask), voltage, current. PoE-capable ports only |
| Download / Upload | `stat/device` → `port_table[].rx_bytes-r` / `tx_bytes-r`, live instantaneous rate |

Disabled by default so a 48-port switch doesn't add 160+ entities most
users never look at port-by-port - enable individual ones from Settings
-> Devices & Services -> Entities.

### Client presence (`device_tracker`, one per client the controller has ever seen via `rest/user`)

State is `home`/`not_home`, with `is_wired`, `is_guest`, `is_blocked`, `last_seen`, `network`, `essid` and `manufacturer` as attributes. Enabled by default - this is the whole point of the feature, unlike the per-port entities.

### Diagnostic

| Entity | Source |
|---|---|
| Realtime Connection (`binary_sensor`) | Whether the WebSocket event stream (see [Polling frequency](#polling-frequency---is-this-live)) is currently connected. Purely informational - the integration works identically either way, just faster when this is `on`. |
| WAN Link / WAN2 Link (`binary_sensor`) | `stat/device` (gateway) → `wan1.up` / `wan2.up` | Connectivity per WAN port; attributes `interface` and `active`. One per WAN port the gateway reports (also an unplugged WAN2, then simply off) |
| Account Permission | The configured account's site role (`admin`/`readonly`/...), from `GET self/sites` - the same check core `unifi` uses for `hub.is_admin`. Lets you see at a glance whether the Control entities below can actually work, without reading logs. |

### Control (write operations - see permissions note above)

| Entity | What it does |
|---|---|
| Locate (`switch`) | Starts/stops a device's locate (blink LED) mode. Purely cosmetic, fully reversible, enabled by default. **Verified live**: actually toggled a real gateway's LED on then off. |
| LED (`switch`) | Turns a device's status LED persistently on/off (distinct from Locate's temporary blink) - the permanent "keep it dark" preference. Cosmetic, enabled by default. |
| Port PoE (`switch`, per switch port, **disabled by default**) | Turns PoE power on ("auto") or off for one port. This can disconnect whatever is plugged into that port (an AP, camera, ...) - only enable it for a specific port you've deliberately chosen to control. |
| Port Enabled (`switch`, per port, **disabled by default**) | Enables/disables a port's forwarding at the link level - same risk as Port PoE, just not power-based. A port can have both entities if it supports both. |
| Block Client (`switch`, per client, **disabled by default**) | Blocks/unblocks a client from the network entirely - the classic parental-control/access-control action. |
| WLAN (`switch`, per SSID, **disabled by default**) | `rest/wlanconf` → `enabled`; turning it off sets `enabled: false` on that WLAN. Disables the SSID for **every** client on it at once (including Home Assistant's own devices if they use it), so it is opt-in per SSID like the other disruptive switches. Needs the same Admin account permission as the other controls |
| Reconnect Client (`button`, per client, **disabled by default**) | Forces a connected client to disconnect and immediately re-associate - not a block, just a nudge for a client stuck on a bad AP/band. |
| Wake (`button`, per wired client, **disabled by default**) | Wakes a sleeping wired client: the UniFi gateway sends the Wake-on-LAN packet itself, so it reaches clients on any VLAN (unlike HA's own `wake_on_lan`, which broadcasts from the HA host's subnet). Uses the internal `v2/api/site/<site>/wake-on-lan/<mac>` endpoint behind the Wake-on-LAN button UniFi Network **11.1** added - older controllers reject it. Also available as the action `unifi_network_plus.wake_on_lan` (field `mac`, plus `config_entry_id` with more than one controller), which works without enabling any button. |
| Restart (`button`, per device, **disabled by default**) | Soft-restarts a device. Real, disruptive action - the device and everything connected through it briefly goes offline. |
| Power Cycle (`button`, per PoE port, **disabled by default**) | Momentarily cuts and restores PoE power to one port - a nudge for a stuck PoE device without leaving it off, unlike the PoE switch above. |

All of the above go **unavailable** (not just fail on use) when Account
Permission reports anything other than `admin`.

The Firmware `update` entity is **read-only** (detects, doesn't install -
see [Roadmap](#roadmap-toward-feature-parity)). WiFi connectivity success
rate (association/auth/DHCP/DNS %) was investigated but not implemented -
not present anywhere in the tested controller's payloads.

## Polling frequency - is this "live"?

Mostly. A background WebSocket connection to the controller's real-time
event feed (the same one the UniFi app uses) runs alongside normal REST
polling (default 60s, configurable 15-3600s). It doesn't parse/merge the
WebSocket payloads (UniFi's event schema is only partially documented -
see "Bugs found" for how much that already cost on the REST side);
instead any event just triggers an early REST refresh, debounced ~1.5s.
Most state changes show up within a couple of seconds instead of waiting
for the next poll.

Strictly additive and safe to lose: the coordinator's own polling timer
never stops, so if the WebSocket drops (older controllers, network
hiccups, reboot) it falls back to plain polling with automatic reconnect
(exponential backoff, jittered so multiple HA restarts don't hammer the
controller's login rate limit at once). The *Realtime Connection*
diagnostic `binary_sensor` (enabled by default) shows which mode you're
currently getting.

## Auto-discovery of new devices

Yes - `sensor.py` registers a coordinator listener, not just a one-time
entity list at startup. Every poll checks for device MACs / AP radios not
seen before and adds entities for them on the fly. Adopt a new AP or
switch and its sensors appear automatically within one poll interval - no
Home Assistant restart or re-adding the integration required.

The reverse works too. A device the controller no longer lists at all
(forgotten or removed, as opposed to merely offline - offline devices keep
showing up) is removed from Home Assistant together with its entities after
10 consecutive polls without it. An empty device list from the controller
is ignored, so a glitch can't wipe anything. You can also delete such a
device by hand from its device page; the integration allows that only while
the controller doesn't report the device.

Presence trackers follow the same rule: a client that was deleted from the
controller's client list loses its tracker entity after 10 polls.

Some entities are only created once the controller reports a value for
them, so they don't sit at "unavailable" forever: Anomalies, the
switch-level and per-port PoE Power sensors (a switch without PoE gets
none), Overheating (APs report `null`) and WAN2 Availability (single-WAN
setups have none). If a value shows up later, the entity appears on the
next poll.

## What was verified vs. what still needs checking on your controller

Tested end-to-end (real login, every endpoint and sensor except WAN
Packet Loss, every per-device metric across one `uap`/`usw`/`uxg`)
against one UniFi OS console (Cloud Key Gen2 Plus, Network 10.6.106 and, as of this release, 11.0.83 RC; single
site, 5 APs, 4 switches, 90 known clients). The write/control path was
verified live too with a "Full Management" account: Locate actually
toggled a real device's LED on then off, on 10.6.106 and again on 11.0.83
(the other write actions were only exercised on 10.6.106). What it does *not* cover:

- Classic (non-UniFi-OS) controllers / Cloud Key Gen1 - the classic
  `/api/login` + `/api/s/<site>/...` code path is implemented and unit
  tested against mocked responses, but not exercised against a real
  classic controller.
- Other UniFi OS console models/firmware versions - field names
  (`radio_table_stats.cu_total`/`tx_retries`, `wan-rx_bytes`, `isp_name`,
  `uptime_stats.WAN.*`) may differ on older/newer firmware.
- **WAN Packet Loss**: no field for this was found in the tested
  controller's `stat/report` or `stat/health` responses at all (only WAN
  *latency* and *availability* were present). The sensor is implemented
  defensively (stays `unavailable` rather than showing 0), but the field
  name list in `parsing.py::parse_wan_throughput` is still a guess.

If any of your sensors stay `unavailable` or look wrong, enable debug
logging (`custom_components.unifi_network_plus: debug` in
`configuration.yaml`) and compare against the UniFi Network app's own
dashboard, then adjust the field-name candidates in `parsing.py`.

## Installation

### HACS

1. HACS → Integrations → search for "UniFi Network+" → Download (or use the button at the top).
2. Restart Home Assistant.
3. Settings → Devices & Services → Add Integration → "UniFi Network+".

### Manual

1. Copy `custom_components/unifi_network_plus` into your Home Assistant `config/custom_components/` folder.
2. Restart Home Assistant.
3. Settings → Devices & Services → Add Integration → "UniFi Network+".

## Setup

You will need:

- The controller's host/IP (the UniFi OS console or Cloud Key, typically reachable at `https://<host>/`).
- A **local** account with (at minimum) read access to the site.
- The site name (`default` unless you use multiple sites).

**Recommended: create a dedicated local account** rather than reusing
your Ubiquiti cloud/admin login (UniFi Network app: Settings → Admins →
Add Admin → "Restrict to local access only") - limits the blast radius
if credentials stored in Home Assistant were ever compromised.

**"View Only" vs. "Full Management":** "View Only" covers every
sensor/binary_sensor/update entity. The **Control** entities need "Full
Management" - tested live against a "View Only" account, which the
controller correctly rejects with HTTP 403 (surfaced as a log error, not
a silent failure). Grant "Full Management" only if you want those.

Note: the controller rate-limits failed logins (`AUTHENTICATION_FAILED_LIMIT_REACHED`,
HTTP 429) - wait a minute before retrying if you hit it while testing credentials.

Config flow fields:

| Field | Notes |
|---|---|
| Controller address | e.g. `192.168.1.1` or `unifi.local`; a leading `https://` is removed for you |
| Username / Password | the dedicated local account above |
| Advanced (collapsed): Site name | `default` unless you run multiple sites |
| Advanced: Port | `443` for UniFi OS consoles, `8443` for a classic controller |
| Advanced: Verify SSL certificate | off by default (most controllers use a self-signed cert); enable if you have a trusted cert |

Scan interval (default 60 s), the number of top clients (default 5) and
**Track clients** (default on; turn off if you only want the UniFi devices -
no presence trackers, block switches or reconnect buttons, and existing ones
are removed) are under **Configure** on the integration card. **Reconfigure** (three-dot menu)
changes host, port, account or SSL later without removing the integration;
leave the password empty there to keep the current one. If the controller
rejects the login (for example after a password change), Home Assistant
offers a re-authentication form.

**Troubleshooting:** Settings → Devices & Services → UniFi Network+ → the
three-dot menu on the integration card → "Download diagnostics" gives a
JSON snapshot of the last poll (config, site role, every parsed
sensor/device/client value) to attach to a bug report. Host, username,
password, MAC addresses, IPs, hostnames and SSIDs are all redacted before
the file is generated - nothing identifying leaves your machine.

## Preparing for a controller upgrade

`tools/schema_snapshot.py` records the field paths and types (never values)
of every endpoint this integration reads. Snapshot before an upgrade, again
after, and diff - removed or retyped fields point at exactly what to fix:

```bash
UNIFI_HOST=... UNIFI_USER=... UNIFI_PASS=... python3 tools/schema_snapshot.py snapshot > before.json
python3 tools/schema_snapshot.py diff before.json after.json
```

## Repository layout

- `custom_components/unifi_network_plus/` - integration source
  - `api.py` - local REST client (auth, CSRF, endpoints)
  - `parsing.py` - pure functions turning raw JSON into typed data (unit tested)
  - `coordinator.py` - `DataUpdateCoordinator` polling glue
  - `config_flow.py`, `sensor.py`, `const.py`, `__init__.py`
  - `brand/` - icon/logo, reused from HA's own core-`unifi` brand assets
- `tests/` - `pytest` unit tests (parsing + mocked-HTTP API client), no live controller required
- `hacs.json`, `LICENSE`, `.github/workflows/` - HACS/CI plumbing

## Development / running tests

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-test.txt
pytest -q
```

## Roadmap toward feature parity

The intent is a complete replacement for core `unifi`, not just a
companion - entity count alone isn't feature parity; the write/control
path and client presence were the real remaining gap, and both are done.

**Done:** all stats/diagnostics from the intro; client presence
(`device_tracker`, one per client ever seen, from `rest/user` +
`stat/sta`); Block/Reconnect Client; Wake-on-LAN (Network 11.1+); Locate, LED, PoE port, Port Enabled, WLAN
switches, Restart and PoE Power Cycle buttons, all gated on an **Account
Permission** sensor (site-role check, same mechanism core's `hub.is_admin`
uses) so they go unavailable up front rather than failing on first use.
Verified live: Locate actually toggled a real gateway's LED on then off.

**Not done, deliberately:**

| Item | Why deferred |
|---|---|
| Firmware `update.async_install` | Mechanism is confirmed (`cmd/devmgr` upgrade), but a remote firmware flash is the highest-risk write this integration could do - needs its own explicit sign-off. |
| WAN Packet Loss | No matching field found in the tested controller's responses at all - `parsing.py` has a candidate list ready if one turns up on another firmware version. |
| Validate on a classic (non-UniFi-OS) controller / other firmware versions | Only unit-tested against mocked responses so far, not a real classic controller. |
| Firewall/DPI/traffic policy, smart plug control | Out of scope so far - a materially larger surface than device/client control. |

## On UniFi's official REST API (developer.ui.com)

UniFi Network ships an official, versioned, API-key-authenticated REST
API (`X-API-KEY` header, separate from the username/password this
integration otherwise uses) - evaluated as a possible replacement for
some of the reverse-engineered legacy endpoints above, via its published
OpenAPI spec. Decided against adopting it for anything this integration
already does: its device/port/client "actions" are much more limited
than the legacy API (`RESTART` only for devices - no locate; `POWER_CYCLE`
only for ports - no persistent on/off; guest-portal authorize/
unauthorize only for clients - no block/reconnect), and its device
statistics endpoint is leaner than `stat/device` (no satisfaction,
anomalies, overheating, or per-port detail). It's a good fit for exactly
one thing this integration doesn't do yet: WiFi Broadcast (SSID)
management has a clean, official `enabled` field - see item 8 above if
that gets built.

## Bundled automation blueprints

Four ready-made [blueprints](https://www.home-assistant.io/docs/automation/using_blueprints/)
ship under `blueprints/automation/unifi_network_plus/` - optional, not
enabled by anything on their own. Import one from Settings -> Automations
-> Blueprints -> Import Blueprint, using the raw GitHub URL of the file,
or copy it into your own `config/blueprints/automation/` folder.

| Blueprint | What it does |
|---|---|
| `device_problem_alert.yaml` | Notify when any of the Overheating binary_sensors turns on, or an Anomalies sensor rises above zero. |
| `client_presence_notify.yaml` | Notify when one or more `device_tracker` clients arrive home or leave (each direction toggleable). |
| `wake_on_arrival.yaml` | Wake a wired PC/NAS via Wake-on-LAN when a person or device tracker arrives home, within a time window (Network 11.1+). |
| `wan_outage_alert.yaml` | Notify when WAN Availability drops below a threshold for a sustained period (avoids false alarms from one brief blip). |

Each takes a generic "notification action" input (mobile app, TTS,
whatever) plus a ready-made `{{ alert_message }}`/`{{ presence_message }}`/
`{{ availability_message }}` variable for your message text. Verified
against HA's real blueprint-loading code path (schema validation + input
substitution), not just eyeballed.


## Support

- Issues: https://github.com/42bios/unifi-network-plus/issues

<a href="https://www.buymeacoffee.com/42bios">
  <img
    src="https://cdn.buymeacoffee.com/buttons/v2/arial-yellow.png"
    alt="Buy Me a Coffee"
    width="140"
  />
</a>

## License

MIT - see [LICENSE](LICENSE).

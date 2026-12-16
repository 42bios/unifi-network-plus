"""Unit tests for parsing.py using fixture-style raw UniFi JSON payloads.

These do not require networking or Home Assistant - they exercise the pure
parsing functions directly against representative response shapes (the
``stat/health`` "wan" subsystem fixtures below are trimmed from an actual
live UDM-family controller response, not guessed).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "unifi_network_plus"))

from parsing import (  # noqa: E402
    decode_poe_caps,
    MissingDeviceTracker,
    parse_wan_links,
    parse_wlans,
    MonthlyCounterAccumulator,
    RadioRetryRateTracker,
    merge_wan_fallback,
    parse_wan_counters,
    poe_standard_for_class,
    parse_devices,
    parse_health,
    parse_monthly_usage,
    parse_network_health,
    parse_top_clients,
    parse_tracked_clients,
    parse_wan_health,
    parse_wan_throughput,
)


def test_parse_wan_throughput_empty() -> None:
    result = parse_wan_throughput([])
    assert result.download_mbps is None
    assert result.upload_mbps is None
    assert result.latency_ms is None
    assert result.packet_loss_percent is None


def test_parse_wan_throughput_picks_latest_and_converts_units() -> None:
    # UniFi report samples carry the byte total *for that one bucket*, not a
    # running lifetime counter (confirmed against a live controller - values
    # were observed to vary independently between consecutive buckets).
    samples = [
        {
            "time": 0,
            "wan-rx_bytes": 300_000_000,
            "wan-tx_bytes": 37_500_000,
            "wan-latency_avg": 12.5,
        },
        {
            "time": 300_000,  # later bucket wins
            "wan-rx_bytes": 600_000_000,  # * 8 / 1e6 / 300s -> 16 Mbps
            "wan-tx_bytes": 75_000_000,  # * 8 / 1e6 / 300s -> 2 Mbps
            "wan-latency_avg": 8.0,
        },
    ]
    result = parse_wan_throughput(samples, now_ms=10_000_000)
    assert result.timestamp == 300_000
    assert result.download_mbps == 16.0
    assert result.upload_mbps == 2.0
    assert result.latency_ms == 8.0


def test_parse_wan_throughput_skips_the_bucket_that_is_still_filling() -> None:
    # ``time`` is the bucket START; the newest bucket is still in progress and
    # would understate the rate (a partial byte count divided by the full
    # 300 s). Regression for the sensor reading ~50 % too low.
    samples = [
        {"time": 0, "wan-rx_bytes": 600_000_000, "wan-tx_bytes": 75_000_000},  # complete: 16 / 2 Mbps
        {"time": 300_000, "wan-rx_bytes": 5_000_000, "wan-tx_bytes": 1_000_000},  # still filling
    ]
    # now = 3 min into the second bucket -> only the first has fully elapsed
    result = parse_wan_throughput(samples, now_ms=300_000 + 180_000)
    assert result.timestamp == 0
    assert result.download_mbps == 16.0
    assert result.upload_mbps == 2.0


def test_parse_wan_throughput_falls_back_when_no_bucket_is_complete() -> None:
    samples = [{"time": 300_000, "wan-rx_bytes": 30_000_000, "wan-tx_bytes": 0}]
    result = parse_wan_throughput(samples, now_ms=300_000 + 60_000)
    assert result.timestamp == 300_000
    assert result.download_mbps == 0.8


def test_parse_wan_throughput_respects_bucket_seconds() -> None:
    # An hourly-report sample covers a 3600s bucket, not 300s.
    samples = [{"time": 0, "wan-rx_bytes": 3_600_000_000, "wan-tx_bytes": 0}]
    result = parse_wan_throughput(samples, bucket_seconds=3600, now_ms=10_000_000)
    # 3_600_000_000 * 8 / 1e6 / 3600 = 8 Mbps
    assert result.download_mbps == 8.0


def test_parse_wan_throughput_missing_fields_returns_none_not_crash() -> None:
    samples = [{"time": 1000}]
    result = parse_wan_throughput(samples)
    assert result.download_mbps is None
    assert result.upload_mbps is None
    assert result.latency_ms is None
    assert result.packet_loss_percent is None


def test_parse_monthly_usage_filters_by_window_and_sums() -> None:
    samples = [
        {"time": 500, "wan-rx_bytes": 1_000_000_000, "wan-tx_bytes": 500_000_000},  # before window
        {"time": 2_000, "wan-rx_bytes": 2_000_000_000, "wan-tx_bytes": 1_000_000_000},
        {"time": 3_000, "wan-rx_bytes": 1_000_000_000, "wan-tx_bytes": 0},
    ]
    result = parse_monthly_usage(samples, month_epoch_start_ms=1_000)
    assert result.days_counted == 2
    assert result.download_gb == 3.0
    assert result.upload_gb == 1.0
    assert result.total_gb == 4.0


def test_parse_monthly_usage_no_data() -> None:
    result = parse_monthly_usage([], month_epoch_start_ms=0)
    assert result.total_gb is None
    assert result.days_counted == 0


def test_parse_top_clients_ranks_by_total_traffic() -> None:
    clients = [
        {"name": "laptop", "mac": "aa:bb", "rx_bytes": 100, "tx_bytes": 50, "signal": -60},
        {"name": "phone", "mac": "cc:dd", "rx_bytes": 5000, "tx_bytes": 5000, "is_wired": False},
        {"hostname": "nas", "mac": "ee:ff", "rx_bytes": 900000, "tx_bytes": 100000, "is_wired": True},
    ]
    top = parse_top_clients(clients, count=2)
    assert len(top) == 2
    assert top[0].name == "nas"
    assert top[0].is_wired is True
    assert top[1].name == "phone"


def test_parse_top_clients_count_zero() -> None:
    clients = [{"name": "a", "mac": "1", "rx_bytes": 1, "tx_bytes": 1}]
    assert parse_top_clients(clients, count=0) == []


def test_parse_top_clients_missing_name_falls_back_to_mac() -> None:
    clients = [{"mac": "11:22:33", "rx_bytes": 10, "tx_bytes": 10}]
    top = parse_top_clients(clients, count=5)
    assert top[0].name == "11:22:33"


def test_parse_top_clients_wireless_extras_from_live_fixture() -> None:
    # Trimmed from a real wireless stat/sta entry on a live UDM-family
    # controller - not a guess.
    client = {
        "name": "Bambu Lab H2D",
        "mac": "aa:bb:cc:dd:ee:10",
        "rx_bytes": 12368140584,
        "tx_bytes": 626868121,
        "is_wired": False,
        "signal": -56,
        "ccq": 333,
        "essid": "MyHomeWiFi",
        "channel": 36,
        "network": "CLIENTS",
        "vlan": 30,
        "uptime": 1765781,
    }
    top = parse_top_clients([client], count=1)
    assert top[0].ccq == 333
    assert top[0].essid == "MyHomeWiFi"
    assert top[0].channel == 36
    assert top[0].uptime_seconds == 1765781
    assert top[0].network_name == "CLIENTS"
    assert top[0].vlan == 30


def test_parse_top_clients_wired_extras_are_none() -> None:
    client = {
        "name": "doorbell",
        "mac": "aa:bb:cc:dd:ee:11",
        "rx_bytes": 245178308082,
        "tx_bytes": 17123691735,
        "is_wired": True,
        # A wired client's payload has no ccq/essid/channel fields at all;
        # simulate that omission rather than asserting on values that
        # wouldn't be there.
    }
    top = parse_top_clients([client], count=1)
    assert top[0].ccq is None
    assert top[0].essid is None
    assert top[0].channel is None


def test_parse_devices_with_radio_table_stats() -> None:
    devices = [
        {
            "mac": "aa:bb:cc",
            "name": "Living Room AP",
            "model": "U6-Pro",
            "type": "uap",
            "state": 1,
            "uptime": 12345,
            "radio_table_stats": [
                {
                    "name": "wifi0", "channel": 36, "cu_total": 22, "tx_retries": 25,
                    "tx_packets": 975, "num_sta": 5, "satisfaction": 98,
                },
                {"name": "wifi1", "channel": 6, "cu_total": 55, "tx_retries": 12, "tx_packets": 88, "num_sta": 8},
            ],
        },
        {"mac": "dd:ee:ff", "name": "Offline Switch", "state": 0},
    ]
    parsed = parse_devices(devices)
    assert len(parsed) == 2

    ap = parsed[0]
    assert ap.is_online is True
    assert len(ap.radios) == 2
    assert ap.radios[0].channel == 36
    assert ap.radios[0].channel_utilization_percent == 22
    # Retries are reported as raw counters. The percentage needs the change
    # between two polls, so a single payload leaves it unset.
    assert ap.radios[0].tx_retries_percent is None
    assert ap.radios[0].tx_retries == 25
    assert ap.radios[0].tx_packets == 975
    assert ap.radios[1].tx_retries_percent is None

    offline = parsed[1]
    assert offline.is_online is False
    assert offline.radios == []


def _radio_poll(tracker: RadioRetryRateTracker, mac: str = "aa:bb:cc", **radios: dict) -> dict:
    """Feed one poll of an AP's radios to ``tracker``; return {radio: percent}."""
    device = {
        "mac": mac, "name": "AP", "type": "uap", "state": 1,
        "radio_table_stats": [{"name": name, **counters} for name, counters in radios.items()],
    }
    updated = tracker.apply(parse_devices([device]))[0]
    return {radio.radio: radio.tx_retries_percent for radio in updated.radios}


def test_radio_tx_retries_needs_two_polls() -> None:
    tracker = RadioRetryRateTracker()
    assert _radio_poll(tracker, wifi0={"tx_retries": 369, "tx_packets": 1000}) == {"wifi0": None}


def test_radio_tx_retries_uses_deltas_not_lifetime_totals() -> None:
    tracker = RadioRetryRateTracker()
    # Lifetime ratio would be 369 / 1369 = 26.95 %.
    _radio_poll(tracker, wifi0={"tx_retries": 369, "tx_packets": 1000})
    # Since the last poll: 10 retries out of 90 + 10 attempts.
    value = _radio_poll(tracker, wifi0={"tx_retries": 379, "tx_packets": 1090})["wifi0"]
    assert value == 10.0
    # And it follows the next interval: 30 / (70 + 30).
    assert _radio_poll(tracker, wifi0={"tx_retries": 409, "tx_packets": 1160})["wifi0"] == 30.0


def test_radio_tx_retries_is_a_percentage_not_a_raw_count() -> None:
    tracker = RadioRetryRateTracker()
    _radio_poll(tracker, wifi0={"tx_retries": 0, "tx_packets": 0})
    # A raw counter far above 100 must never leak into a "%" sensor.
    value = _radio_poll(tracker, wifi0={"tx_retries": 369, "tx_packets": 1000})["wifi0"]
    assert value == 26.95
    assert 0 <= value <= 100


def test_radio_tx_retries_stays_within_bounds() -> None:
    tracker = RadioRetryRateTracker()
    _radio_poll(tracker, wifi0={"tx_retries": 0, "tx_packets": 0})
    assert _radio_poll(tracker, wifi0={"tx_retries": 0, "tx_packets": 500})["wifi0"] == 0.0
    assert _radio_poll(tracker, wifi0={"tx_retries": 500, "tx_packets": 500})["wifi0"] == 100.0
    tracker = RadioRetryRateTracker()
    _radio_poll(tracker, wifi0={"tx_retries": "100", "tx_packets": "100"})
    assert _radio_poll(tracker, wifi0={"tx_retries": "343", "tx_packets": "9857"})["wifi0"] == 2.43


def test_radio_tx_retries_handles_counter_reset() -> None:
    tracker = RadioRetryRateTracker()
    _radio_poll(tracker, wifi0={"tx_retries": 5000, "tx_packets": 90000})
    _radio_poll(tracker, wifi0={"tx_retries": 5100, "tx_packets": 91000})
    # AP rebooted: counters start again from zero, so the current values are
    # the deltas since the reboot: 20 / (180 + 20).
    assert _radio_poll(tracker, wifi0={"tx_retries": 20, "tx_packets": 180})["wifi0"] == 10.0
    # Normal deltas resume from the post-reboot counters.
    assert _radio_poll(tracker, wifi0={"tx_retries": 30, "tx_packets": 370})["wifi0"] == 5.0
    # A reset of only one counter is treated as a reset too: 5 / (400 + 5).
    assert _radio_poll(tracker, wifi0={"tx_retries": 5, "tx_packets": 400})["wifi0"] == 1.23


def test_radio_tx_retries_unavailable_without_traffic_or_usable_counters() -> None:
    tracker = RadioRetryRateTracker()
    _radio_poll(tracker, wifi0={"tx_retries": 100, "tx_packets": 1000})
    # Nothing sent since the previous poll.
    assert _radio_poll(tracker, wifi0={"tx_retries": 100, "tx_packets": 1000})["wifi0"] is None
    # Missing counters do not replace the stored ones.
    assert _radio_poll(tracker, wifi0={"tx_retries": 120})["wifi0"] is None
    assert _radio_poll(tracker, wifi0={"tx_packets": 1100})["wifi0"] is None
    assert _radio_poll(tracker, wifi0={"tx_retries": -1, "tx_packets": 1100})["wifi0"] is None
    assert _radio_poll(tracker, wifi0={"tx_retries": "n/a", "tx_packets": 1100})["wifi0"] is None
    # 20 / (100 + 20) compared with the last good poll (100, 1000).
    assert _radio_poll(tracker, wifi0={"tx_retries": 120, "tx_packets": 1100})["wifi0"] == 16.67


def test_radio_tx_retries_tracks_each_radio_separately() -> None:
    tracker = RadioRetryRateTracker()
    _radio_poll(tracker, wifi0={"tx_retries": 0, "tx_packets": 0}, wifi1={"tx_retries": 50, "tx_packets": 50})
    _radio_poll(tracker, mac="dd:ee:ff", wifi0={"tx_retries": 10, "tx_packets": 10})
    result = _radio_poll(
        tracker, wifi0={"tx_retries": 10, "tx_packets": 90}, wifi1={"tx_retries": 50, "tx_packets": 150}
    )
    assert result == {"wifi0": 10.0, "wifi1": 0.0}
    # The other AP has its own baseline: first poll there was above.
    assert _radio_poll(tracker, mac="dd:ee:ff", wifi0={"tx_retries": 40, "tx_packets": 80})["wifi0"] == 30.0


def test_parse_devices_ignores_malformed_radio_entries() -> None:
    devices = [{"mac": "1", "name": "x", "state": 1, "radio_table_stats": ["not-a-dict", None, 5]}]
    parsed = parse_devices(devices)
    assert parsed[0].radios == []


def test_parse_health_basic() -> None:
    health = [
        {"subsystem": "wan", "status": "ok", "wan_ip": "1.2.3.4", "gw_mac": "aa:bb", "num_user": 12},
        {"subsystem": "wlan", "status": "warning"},
    ]
    parsed = parse_health(health)
    assert parsed[0].subsystem == "wan"
    assert parsed[0].num_user == 12
    assert parsed[1].status == "warning"
    assert parsed[1].num_user is None


# Trimmed from an actual live UDM-family controller's stat/health response -
# not a guess. Only the fields parse_wan_health() reads are kept.
_LIVE_WAN_HEALTH_FIXTURE = {
    "subsystem": "wan",
    "status": "ok",
    "wan_ip": "203.0.113.42",
    "isp_name": "Example Municipal Utility",
    "rx_bytes-r": 410688,
    "tx_bytes-r": 412003,
    "uptime_stats": {
        "WAN": {
            "availability": 100.0,
            "latency_average": 8,
        },
        "WAN2": {
            "availability": 0.0,
        },
    },
}


def test_parse_wan_health_extracts_isp_latency_and_live_rate() -> None:
    result = parse_wan_health([_LIVE_WAN_HEALTH_FIXTURE, {"subsystem": "wlan", "status": "ok"}])
    assert result.isp_name == "Example Municipal Utility"
    assert result.availability_percent == 100.0
    assert result.latency_ms == 8.0
    # 410688 bytes/s * 8 / 1e6 = 3.29 Mbps
    assert result.rx_rate_mbps == 3.29
    assert result.tx_rate_mbps == 3.3
    # No second WAN configured on the controller this was captured from -
    # still a real "WAN2" entry, just reporting 0% availability.
    assert result.wan2_availability_percent == 0.0


def test_parse_wan_health_extracts_wan_ip() -> None:
    result = parse_wan_health([_LIVE_WAN_HEALTH_FIXTURE])
    assert result.wan_ip == "203.0.113.42"


def test_parse_wan_health_wan_ip_missing_or_blank_is_none() -> None:
    assert parse_wan_health([]).wan_ip is None  # no "wan" subsystem at all
    assert parse_wan_health([{"subsystem": "wan", "status": "ok"}]).wan_ip is None
    assert parse_wan_health([{"subsystem": "wan", "wan_ip": ""}]).wan_ip is None
    assert parse_wan_health([{"subsystem": "wan", "wan_ip": "   "}]).wan_ip is None
    assert parse_wan_health([{"subsystem": "wan", "wan_ip": None}]).wan_ip is None
    assert parse_wan_health([{"subsystem": "wan", "wan_ip": 12345}]).wan_ip is None


def test_parse_wan_health_wan_ip_ignores_other_subsystems() -> None:
    entries = [{"subsystem": "lan", "wan_ip": "198.51.100.7"}, {"subsystem": "wan", "wan_ip": " 203.0.113.10 "}]
    assert parse_wan_health(entries).wan_ip == "203.0.113.10"
    assert parse_wan_health([{"subsystem": "lan", "wan_ip": "198.51.100.7"}]).wan_ip is None


def test_parse_wan_health_availability_rounded_to_two_decimals() -> None:
    # Confirmed live: the controller sends this as a long, un-rounded
    # float (e.g. 99.930600002408), not a clean percentage - regression
    # test for exactly that reported value.
    fixture = {
        "subsystem": "wan",
        "uptime_stats": {
            "WAN": {"availability": 99.930600002408},
            "WAN2": {"availability": 87.123456789},
        },
    }
    result = parse_wan_health([fixture])
    assert result.availability_percent == 99.93
    assert result.wan2_availability_percent == 87.12


def test_parse_wan_health_no_wan_subsystem_returns_empty() -> None:
    result = parse_wan_health([{"subsystem": "wlan", "status": "ok"}])
    assert result.isp_name is None
    assert result.availability_percent is None
    assert result.latency_ms is None
    assert result.wan2_availability_percent is None


def test_parse_wan_health_missing_uptime_stats_does_not_crash() -> None:
    result = parse_wan_health([{"subsystem": "wan", "isp_name": "Some ISP"}])
    assert result.isp_name == "Some ISP"
    assert result.availability_percent is None
    assert result.latency_ms is None
    assert result.wan2_availability_percent is None


def test_parse_wan_health_no_wan2_entry_is_none_not_zero() -> None:
    # A controller with no WAN2 monitor entry at all (the common case) must
    # come back as None, not 0.0 - the distinction the Wan2AvailabilitySensor
    # relies on to go unavailable rather than showing a misleading 0%.
    health = [{"subsystem": "wan", "uptime_stats": {"WAN": {"availability": 100.0}}}]
    result = parse_wan_health(health)
    assert result.wan2_availability_percent is None


# Trimmed from an actual live UDM-family controller's stat/health response.
_LIVE_NETWORK_HEALTH_FIXTURE = [
    {
        "subsystem": "wlan",
        "status": "ok",
        "num_ap": 5,
        "num_guest": 2,
        "num_iot": 3,
    },
    {
        "subsystem": "lan",
        "status": "ok",
        "num_sw": 4,
        "num_guest": 0,
        "num_iot": 1,
    },
    {
        "subsystem": "www",
        "status": "ok",
        "drops": 2,
        "xput_down": 245.3,
        "xput_up": 41.7,
        "speedtest_ping": 9,
        "speedtest_lastrun": 1790150452,
    },
]


def test_parse_network_health_extracts_all_fields() -> None:
    result = parse_network_health(_LIVE_NETWORK_HEALTH_FIXTURE)
    assert result.connected_aps == 5
    assert result.switch_count == 4
    assert result.guest_clients == 2  # 2 (wlan) + 0 (lan)
    assert result.iot_clients == 4  # 3 (wlan) + 1 (lan)
    assert result.speedtest_download_mbps == 245.3
    assert result.speedtest_upload_mbps == 41.7
    assert result.speedtest_ping_ms == 9.0
    assert result.speedtest_last_run == 1790150452
    assert result.wan_drops == 2


def test_parse_network_health_idle_speedtest_reads_zero_not_none() -> None:
    # A controller that hasn't run a speed test recently reports 0.0, not a
    # missing field - distinguishing "never run" from "ran, got 0 Mbps"
    # isn't possible from this payload, so we surface the 0 as-is rather
    # than hiding it (speedtest_last_run tells the user how stale it is).
    result = parse_network_health([{"subsystem": "www", "xput_down": 0.0, "xput_up": 0.0}])
    assert result.speedtest_download_mbps == 0.0
    assert result.speedtest_upload_mbps == 0.0


def test_parse_network_health_missing_subsystems_returns_none() -> None:
    result = parse_network_health([])
    assert result.connected_aps is None
    assert result.switch_count is None
    assert result.guest_clients is None
    assert result.speedtest_download_mbps is None


# Trimmed from a live controller's stat/device response for one AP, one
# switch, and one gateway - only the fields the new per-device sensors read.
_LIVE_AP_DEVICE_FIXTURE = {
    "mac": "aa:bb:cc:dd:ee:01",
    "name": "U6-PRO-LIVINGROOM",
    "model": "UAP6MP",
    "type": "uap",
    "state": 1,
    "uptime": 9828411,
    "num_sta": 12,
    "satisfaction": 98,
    "system-stats": {"cpu": "4.7", "mem": "66.5", "uptime": "9828411"},
    "version": "6.8.2.15592",
    "displayable_version": "6.8.2",
    "upgradable": False,
}

_LIVE_SWITCH_DEVICE_FIXTURE = {
    "mac": "aa:bb:cc:dd:ee:02",
    "name": "Kern-Switch",
    "model": "USW-Pro-48-PoE",
    "type": "usw",
    "state": 1,
    "uptime": 500000,
    "num_sta": 33,
    "satisfaction": 92,
    "system-stats": {"cpu": "2.3", "mem": "80.2"},
    "anomalies": -1,
    "overheating": None,
    "port_table": [
        {
            "port_idx": 1,
            "up": True,
            "poe_power": "12.34",
            "speed": 1000,
            "name": "Port 1",
            "media": "GE",
            "rx_bytes-r": 779.3106246576455,
            "tx_bytes-r": 119.49443103203426,
            "last_connection": {
                "connected": True,
                "mac": "aa:bb:cc:dd:ee:12",
                "ip": "192.168.1.20",
                "last_seen": 1775084131,
                "connected_at": 1775084131,
            },
        },
        {"port_idx": 2, "up": True, "poe_power": "0.00", "speed": 100, "name": "Port 2", "media": "GE"},
        {"port_idx": 3, "up": False, "speed": 0, "name": "Port 3", "media": "GE"},
        {"port_idx": 4, "up": True, "name": "Port 4"},  # no poe_power key at all (non-PoE port)
        {"port_idx": 5, "up": True, "speed": 10000, "name": "SFP+ Uplink", "media": "SFP+"},
    ],
}

_LIVE_GATEWAY_DEVICE_FIXTURE = {
    "mac": "aa:bb:cc:dd:ee:03",
    "name": "UXG-PRO",
    "model": "UXG-Pro",
    "type": "uxg",
    "state": 1,
    "uptime": 4301070,
    "num_sta": 33,
    "system-stats": {"cpu": "20.6", "mem": "60.3"},
    "temperatures": [
        {"name": "CPU", "type": "cpu", "value": 44.75},
        {"name": "Local", "type": "board", "value": 42.5},
    ],
    "storage": [{"mount_point": "/persistent", "size": 2040373248, "used": 15134720}],
    # Trimmed from a real UXG-PRO's port_table - confirmed live that
    # gateways carry a port_table too (WAN/WAN2/LAN/SFP+), not just switches.
    "port_table": [
        {"port_idx": 1, "up": False, "media": "GE", "name": "Port 1", "network_name": "wan2"},
        {"port_idx": 2, "up": False, "media": "GE", "name": "Port 2", "network_name": "lan"},
        {
            "port_idx": 3,
            "up": True,
            "media": "SFP+",
            "speed": 1000,
            "name": "SFP+ 1",
            "network_name": "wan",
            "rx_bytes-r": 14007,
            "tx_bytes-r": 900518,
        },
    ],
}


def test_parse_devices_ap_metrics() -> None:
    device = parse_devices([_LIVE_AP_DEVICE_FIXTURE])[0]
    assert device.cpu_percent == 4.7
    assert device.memory_percent == 66.5
    assert device.satisfaction_percent == 98.0
    assert device.client_count == 12
    # AP-only fixture: gateway/switch-only fields stay None.
    assert device.cpu_temp_celsius is None
    assert device.storage_percent is None
    assert device.poe_power_watts is None
    assert device.active_ports is None


def test_parse_devices_satisfaction_sentinel_minus_one_is_none() -> None:
    # UniFi uses -1 as "no data yet" (e.g. a radio/device with zero
    # connected clients) - confirmed live - not a real negative percentage.
    fixture = {**_LIVE_AP_DEVICE_FIXTURE, "satisfaction": -1}
    device = parse_devices([fixture])[0]
    assert device.satisfaction_percent is None


def test_parse_devices_switch_aggregates_ports() -> None:
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]
    assert device.satisfaction_percent == 92.0
    # 12.34 + 0.00 (port 3 excluded: down but has no poe_power anyway; port
    # 4 excluded: no poe_power key at all, i.e. not a PoE-capable port)
    assert device.poe_power_watts == 12.34
    assert device.active_ports == 4  # ports 1, 2, 4, 5 are up
    assert device.total_ports == 5


def test_parse_devices_switch_per_port_detail() -> None:
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]
    assert len(device.ports) == 5
    port1 = device.ports[0]
    assert port1.port_idx == 1
    assert port1.name == "Port 1"
    assert port1.is_up is True
    assert port1.speed_mbps == 1000
    assert port1.poe_power_watts == 12.34
    assert port1.media == "GE"
    # 779.3106246576455 * 8 / 1e6, 119.49443103203426 * 8 / 1e6
    assert port1.rx_mbps == 0.006
    assert port1.tx_mbps == 0.001
    port4 = device.ports[3]
    assert port4.poe_power_watts is None  # no poe_power key on this port
    assert port4.rx_mbps is None  # no rx_bytes-r key on this port
    port5 = device.ports[4]
    assert port5.media == "SFP+"  # fibre/DAC uplink, not copper


def test_parse_devices_port_enabled_from_inverted_port_security_field() -> None:
    fixture = {
        **_LIVE_SWITCH_DEVICE_FIXTURE,
        "port_table": [
            {"port_idx": 1, "up": True, "name": "Port 1", "port_security_enabled": False},
            {"port_idx": 2, "up": True, "name": "Port 2", "port_security_enabled": True},
            {"port_idx": 3, "up": True, "name": "Port 3"},  # key absent entirely
        ],
    }
    device = parse_devices([fixture])[0]
    assert device.ports[0].port_enabled is True
    assert device.ports[1].port_enabled is False
    assert device.ports[2].port_enabled is None


def test_parse_devices_port_poe_negotiation_from_live_shapes() -> None:
    # Shapes taken from a live Switch Pro 48 PoE: a bt-capable port (caps 35)
    # powering a class-4 device, an af/at port (caps 3) with nothing attached
    # ("Unknown" class, poe_good False), and a non-PoE port (caps 0).
    fixture = {
        **_LIVE_SWITCH_DEVICE_FIXTURE,
        "port_table": [
            {"port_idx": 1, "name": "P1", "up": True, "poe_caps": 35, "poe_class": "Class 4",
             "poe_good": True, "poe_voltage": "53.1", "poe_current": "120.5", "poe_mode": "auto"},
            {"port_idx": 2, "name": "P2", "up": False, "poe_caps": 3, "poe_class": "Unknown",
             "poe_good": False, "poe_mode": "auto"},
            {"port_idx": 3, "name": "P3", "up": True, "poe_caps": 0},
        ],
    }
    p1, p2, p3 = parse_devices([fixture])[0].ports
    assert p1.poe_class_number == 4
    assert p1.poe_standard_in_use == "PoE+ (802.3at)"
    assert p1.poe_supported_standards == ["802.3af", "802.3at", "802.3bt"]
    assert (p1.poe_voltage_volts, p1.poe_current_ma, p1.poe_good) == (53.1, 120.5, True)
    assert p2.poe_class_number is None and p2.poe_standard_in_use is None
    assert p2.poe_supported_standards == ["802.3af", "802.3at"]
    assert p3.poe_supported_standards == [] and p3.poe_good is None


def test_poe_standard_for_class_boundaries() -> None:
    assert poe_standard_for_class(None) is None
    assert [poe_standard_for_class(c) for c in (0, 3, 4, 5, 8)] == [
        "PoE (802.3af)", "PoE (802.3af)", "PoE+ (802.3at)", "PoE++ (802.3bt)", "PoE++ (802.3bt)"
    ]


def test_decode_poe_caps_ignores_unknown_bits() -> None:
    assert decode_poe_caps(None) == [] and decode_poe_caps(0) == []
    assert decode_poe_caps(1) == ["802.3af"]
    assert decode_poe_caps(64 | 2) == ["802.3at"]


def test_parse_devices_led_override() -> None:
    device = parse_devices([{**_LIVE_SWITCH_DEVICE_FIXTURE, "led_override": "off"}])[0]
    assert device.led_override == "off"
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]  # key absent
    assert device.led_override is None


def test_parse_devices_port_connected_mac_ip_from_last_connection() -> None:
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]
    port1 = device.ports[0]
    assert port1.connected_mac == "aa:bb:cc:dd:ee:12"
    assert port1.connected_ip == "192.168.1.20"
    # Resolved separately by the coordinator (needs client+device lists),
    # not by parse_devices() alone.
    assert port1.connected_name is None


def test_parse_devices_port_not_connected_has_no_mac() -> None:
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]
    port3 = device.ports[2]  # up=False, no last_connection key at all
    assert port3.connected_mac is None
    assert port3.connected_ip is None


def test_parse_devices_port_last_connection_not_connected_is_ignored() -> None:
    # A last_connection object can be present but stale (connected: False)
    # - e.g. a previously-plugged-in device that's since been unplugged.
    fixture = {
        **_LIVE_SWITCH_DEVICE_FIXTURE,
        "port_table": [
            {
                "port_idx": 1,
                "up": False,
                "name": "Port 1",
                "last_connection": {"connected": False, "mac": "aa:bb:cc:dd:ee:ff"},
            },
        ],
    }
    device = parse_devices([fixture])[0]
    assert device.ports[0].connected_mac is None


def test_parse_devices_anomalies_sentinel_minus_one_is_none() -> None:
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]
    assert device.anomalies is None


def test_parse_devices_anomalies_real_count() -> None:
    fixture = {**_LIVE_SWITCH_DEVICE_FIXTURE, "anomalies": 2}
    device = parse_devices([fixture])[0]
    assert device.anomalies == 2


def test_parse_devices_overheating_null_stays_none() -> None:
    # Confirmed live: seen as null (not false) when the controller has no
    # value to report, not just absent from the payload.
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]
    assert device.overheating is None


def test_parse_devices_overheating_true() -> None:
    fixture = {**_LIVE_SWITCH_DEVICE_FIXTURE, "overheating": True}
    device = parse_devices([fixture])[0]
    assert device.overheating is True


def test_parse_devices_locating() -> None:
    device = parse_devices([{**_LIVE_SWITCH_DEVICE_FIXTURE, "locating": True}])[0]
    assert device.locating is True
    device = parse_devices([{**_LIVE_SWITCH_DEVICE_FIXTURE, "locating": False}])[0]
    assert device.locating is False
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]  # key absent
    assert device.locating is None


def test_parse_devices_port_poe_mode() -> None:
    device = parse_devices([_LIVE_SWITCH_DEVICE_FIXTURE])[0]
    # Port 1 has no poe_mode key in the fixture -> not PoE-capable.
    assert device.ports[0].poe_mode is None

    fixture = {
        **_LIVE_SWITCH_DEVICE_FIXTURE,
        "port_table": [
            {"port_idx": 1, "up": True, "poe_mode": "auto", "name": "Port 1"},
            {"port_idx": 2, "up": True, "poe_mode": "off", "name": "Port 2"},
        ],
    }
    device = parse_devices([fixture])[0]
    assert device.ports[0].poe_mode == "auto"
    assert device.ports[1].poe_mode == "off"


def test_parse_devices_non_switch_has_no_ports() -> None:
    device = parse_devices([_LIVE_AP_DEVICE_FIXTURE])[0]
    assert device.ports == []


def test_parse_devices_firmware_up_to_date() -> None:
    device = parse_devices([_LIVE_AP_DEVICE_FIXTURE])[0]
    assert device.firmware_version == "6.8.2"  # prefers displayable_version
    assert device.firmware_latest_version == "6.8.2"  # not upgradable -> same


def test_parse_devices_firmware_update_available() -> None:
    fixture = {
        **_LIVE_AP_DEVICE_FIXTURE,
        "upgradable": True,
        "upgrade_to_firmware": "6.9.0.99999",
    }
    device = parse_devices([fixture])[0]
    assert device.firmware_version == "6.8.2"
    assert device.firmware_latest_version == "6.9.0.99999"


def test_parse_devices_firmware_upgradable_without_target_falls_back() -> None:
    # Defensive: upgradable=True but no upgrade_to_firmware value shouldn't
    # report "update to None".
    fixture = {**_LIVE_AP_DEVICE_FIXTURE, "upgradable": True, "upgrade_to_firmware": None}
    device = parse_devices([fixture])[0]
    assert device.firmware_latest_version == device.firmware_version


def test_parse_devices_firmware_missing_fields_does_not_crash() -> None:
    device = parse_devices([{"mac": "1", "name": "bare", "type": "uap", "state": 1}])[0]
    assert device.firmware_version is None
    assert device.firmware_latest_version is None


def test_parse_devices_gateway_has_ports_too() -> None:
    # Regression: per-port entities were originally gated to device_type
    # == "usw" only, which incorrectly hid a gateway's WAN/WAN2/LAN/SFP+
    # ports - not just switches carry a port_table.
    device = parse_devices([_LIVE_GATEWAY_DEVICE_FIXTURE])[0]
    assert len(device.ports) == 3
    wan_port = device.ports[2]
    assert wan_port.network_name == "wan"
    assert wan_port.media == "SFP+"
    assert wan_port.is_up is True
    assert wan_port.rx_mbps == 0.112
    wan2_port = device.ports[0]
    assert wan2_port.network_name == "wan2"
    assert wan2_port.is_up is False
    # Gateway ports aren't PoE sources - no poe_mode key at all.
    assert wan_port.poe_mode is None


def test_parse_devices_gateway_temperature_and_storage() -> None:
    device = parse_devices([_LIVE_GATEWAY_DEVICE_FIXTURE])[0]
    assert device.cpu_temp_celsius == 44.75  # "cpu"-typed entry, not "board"
    # 15134720 / 2040373248 * 100 = 0.7...%
    assert device.storage_percent == 0.7
    # Gateway fixture has no radio_table_stats/satisfaction -> AP-only
    # fields stay None/empty, not guessed.
    assert device.satisfaction_percent is None
    assert device.radios == []


def test_parse_devices_udm_gateway_satisfaction() -> None:
    # All-in-one gateways (type "udm", e.g. a Dream Router) serve their own
    # Wi-Fi and report the same satisfaction score as an AP.
    gateway = {"mac": "aa:bb:cc:00:00:01", "name": "Gateway", "type": "udm", "state": 1, "satisfaction": 100}
    assert parse_devices([gateway])[0].satisfaction_percent == 100.0


def test_parse_devices_udm_gateway_satisfaction_no_data_sentinel() -> None:
    gateway = {"mac": "aa:bb:cc:00:00:01", "name": "Gateway", "type": "udm", "state": 1, "satisfaction": -1}
    assert parse_devices([gateway])[0].satisfaction_percent is None
    assert parse_devices([{**gateway, "satisfaction": None}])[0].satisfaction_percent is None


def test_parse_devices_missing_optional_sections_does_not_crash() -> None:
    device = parse_devices([{"mac": "1", "name": "bare", "type": "uxg", "state": 1}])[0]
    assert device.cpu_percent is None
    assert device.cpu_temp_celsius is None
    assert device.storage_percent is None
    assert device.poe_power_watts is None


# Trimmed from real rest/user entries on a live UDM-family controller - not
# a guess. One offline (no matching stat/sta entry), one online.
_LIVE_REST_USER_OFFLINE_FIXTURE = {
    "mac": "aa:bb:cc:dd:ee:13",
    "hostname": "Notebook",
    "is_wired": False,
    "is_guest": False,
    "blocked": False,
    "last_ip": "192.168.1.22",
    "last_seen": 1787861418,
    "last_connection_network_name": "CLIENTS",
    "oui": "Intel Corporate",
}

_LIVE_REST_USER_ONLINE_FIXTURE = {
    "mac": "aa:bb:cc:dd:ee:14",
    "name": "Example UPS Device ",
    "hostname": "apc537FF3",
    "is_wired": True,
    "is_guest": False,
    "blocked": False,
    "last_ip": "192.168.1.21",
    "last_seen": 1790344896,
    "last_connection_network_name": "MGMT",
    "oui": "American Power Conversion Corp",
}


def test_parse_tracked_clients_offline_has_no_stat_sta_entry() -> None:
    result = parse_tracked_clients([_LIVE_REST_USER_OFFLINE_FIXTURE], online_clients=[])
    assert len(result) == 1
    client = result[0]
    assert client.mac == "aa:bb:cc:dd:ee:13"
    assert client.name == "Notebook"
    assert client.is_online is False
    assert client.is_wired is False
    assert client.is_blocked is False
    assert client.ip == "192.168.1.22"
    assert client.last_seen == 1787861418
    assert client.network_name == "CLIENTS"
    assert client.manufacturer == "Intel Corporate"
    # Not in stat/sta -> no live essid, even though wireless.
    assert client.essid is None


def test_parse_tracked_clients_online_matches_stat_sta_by_mac() -> None:
    online_entry = {
        "mac": "aa:bb:cc:dd:ee:14",
        "is_wired": True,
        "ip": "192.168.1.21",
        "network": "MGMT",
    }
    result = parse_tracked_clients([_LIVE_REST_USER_ONLINE_FIXTURE], online_clients=[online_entry])
    assert len(result) == 1
    client = result[0]
    assert client.is_online is True
    assert client.name == "Example UPS Device "  # prefers rest/user's "name" over hostname
    assert client.ip == "192.168.1.21"


def test_parse_tracked_clients_wireless_online_gets_essid() -> None:
    known = {**_LIVE_REST_USER_OFFLINE_FIXTURE}  # wireless, is_wired False
    online_entry = {"mac": known["mac"], "is_wired": False, "essid": "MyHomeWiFi"}
    result = parse_tracked_clients([known], online_clients=[online_entry])
    assert result[0].essid == "MyHomeWiFi"


def test_parse_tracked_clients_blocked_flag() -> None:
    blocked = {**_LIVE_REST_USER_OFFLINE_FIXTURE, "blocked": True}
    result = parse_tracked_clients([blocked], online_clients=[])
    assert result[0].is_blocked is True


def test_parse_tracked_clients_skips_entries_without_mac() -> None:
    result = parse_tracked_clients([{"name": "no-mac-here"}], online_clients=[])
    assert result == []


def test_merge_wan_fallback_uses_health_rates_when_reports_are_empty() -> None:
    # Network 11 (11.0.83): stat/report/* return no samples, stat/health still
    # carries live {rx,tx}_bytes-r rates and the WAN monitor latency.
    health = parse_wan_health([{"subsystem": "wan", "rx_bytes-r": 23313, "tx_bytes-r": 86829,
                                "uptime_stats": {"WAN": {"availability": 99.9, "latency_average": 12}}}])
    merged = merge_wan_fallback(parse_wan_throughput([]), health)
    assert merged.download_mbps == 0.19 and merged.upload_mbps == 0.69
    assert merged.latency_ms == 12


def test_merge_wan_fallback_keeps_report_values_when_present() -> None:
    wan = parse_wan_throughput(
        [{"time": 0, "wan-rx_bytes": 75_000_000, "wan-tx_bytes": 7_500_000}], now_ms=10 * 60 * 1000
    )
    health = parse_wan_health([{"subsystem": "wan", "rx_bytes-r": 1, "tx_bytes-r": 1}])
    assert merge_wan_fallback(wan, health).download_mbps == wan.download_mbps == 2.0


def test_parse_wan_counters_sums_wan1_and_wan2_of_the_gateway() -> None:
    gateway = {"wan1": {"rx_bytes": 100, "tx_bytes": 10}, "wan2": {"rx_bytes": 5, "tx_bytes": 1}}
    switch = {"port_table": []}
    assert parse_wan_counters([switch, gateway]) == (105, 11)
    assert parse_wan_counters([switch]) is None
    assert parse_wan_counters([{"wan1": {"rx_bytes": "x"}}]) is None


def test_monthly_counter_accumulates_deltas_and_survives_gateway_reboot() -> None:
    acc = MonthlyCounterAccumulator()
    acc.update("2026-10", 16, 1_000_000_000, 100_000_000)  # first sample: baseline only
    assert acc.usage(16).total_gb == 0.0
    acc.update("2026-10", 16, 3_000_000_000, 300_000_000)
    assert (acc.usage(16).download_gb, acc.usage(16).upload_gb) == (2.0, 0.2)
    acc.update("2026-10", 17, 500_000_000, 50_000_000)  # reboot: counters restart from zero
    usage = acc.usage(17)
    assert (usage.download_gb, usage.upload_gb, usage.days_counted) == (2.5, 0.25, 2)


def test_monthly_counter_resets_on_new_month_and_roundtrips_through_storage() -> None:
    acc = MonthlyCounterAccumulator()
    acc.update("2026-10", 30, 0, 0)
    acc.update("2026-10", 31, 4_000_000_000, 0)
    restored = MonthlyCounterAccumulator.from_dict(acc.to_dict())
    assert restored.usage(31).download_gb == 4.0
    restored.update("2026-11", 1, 4_500_000_000, 0)  # only traffic since the last sample counts
    assert restored.usage(1).download_gb == 0.5 and restored.usage(1).days_counted == 1
    assert MonthlyCounterAccumulator.from_dict(None).usage(5).total_gb is None


def test_parse_devices_uplink_from_uplink_block_and_parent_fallback() -> None:
    base = {**_LIVE_SWITCH_DEVICE_FIXTURE, "type": "usw"}
    wired = parse_devices([{**base, "uplink": {"uplink_device_name": "Core", "uplink_remote_port": 7}}])[0]
    assert (wired.uplink_device_name, wired.uplink_port) == ("Core", 7)
    parent = parse_devices([{**base, "uplink": {}, "parent_device": {"name": "Core", "port": 3}}])[0]
    assert (parent.uplink_device_name, parent.uplink_port) == ("Core", 3)
    gateway = parse_devices([{**base, "type": "uxg", "uplink": {"uplink_device_name": "ISP"}}])[0]
    assert gateway.uplink_device_name is None


def test_missing_device_tracker_removes_only_after_consecutive_misses() -> None:
    tracker = MissingDeviceTracker(threshold=3)
    known = {"aa", "bb"}
    assert tracker.update(known, {"aa", "bb"}) == set()
    assert tracker.update(known, {"aa"}) == set()
    assert tracker.update(known, {"aa", "bb"}) == set()  # came back: counter resets
    assert tracker.update(known, {"aa"}) == set()
    assert tracker.update(known, {"aa"}) == set()
    assert tracker.update(known, {"aa"}) == {"bb"}


def test_missing_device_tracker_ignores_empty_answer() -> None:
    tracker = MissingDeviceTracker(threshold=1)
    assert tracker.update({"aa"}, set()) == set()
    assert tracker.update({"aa"}, {"zz"}) == {"aa"}


def test_parse_wan_links_reports_state_and_active_uplink() -> None:
    gateway = {
        "type": "uxg",
        "wan1": {"up": True, "is_uplink": True, "ifname": "eth2"},
        "wan2": {"up": False, "is_uplink": False, "ifname": "eth0"},
    }
    links = parse_wan_links([{"type": "usw", "wan1": {"up": True}}, gateway])
    assert [(l.label, l.up, l.is_uplink, l.ifname) for l in links] == [
        ("WAN", True, True, "eth2"),
        ("WAN2", False, False, "eth0"),
    ]
    assert parse_wan_links([{"type": "usw"}]) == []
    assert parse_wan_links([{"type": "uxg", "wan1": {}}])[0].up is None


def test_parse_wlans_keeps_disabled_and_skips_entries_without_id() -> None:
    wlans = parse_wlans(
        [
            {"_id": "w1", "name": "Home", "enabled": True},
            {"_id": "w2", "name": "Guest", "enabled": False, "is_guest": True},
            {"_id": "w3", "name": "NoState"},
            {"name": "NoId", "enabled": True},
        ]
    )
    assert [(w.wlan_id, w.name, w.enabled, w.is_guest) for w in wlans] == [
        ("w1", "Home", True, False),
        ("w2", "Guest", False, True),
        ("w3", "NoState", None, False),
    ]

"""Tests for the diagnostics redaction helpers.

diagnostics.py imports Home Assistant at module level, which is not installed
in the test environment, so minimal stand-ins for the few imported names are
registered for the duration of each test and the module is loaded in isolation.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

PKG_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "unifi_network_plus"


@pytest.fixture()
def diagnostics_module(monkeypatch):
    def fake(name: str, **attrs: object) -> types.ModuleType:
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
        return module

    fake("homeassistant")
    fake("homeassistant.components")
    fake(
        "homeassistant.components.diagnostics",
        REDACTED="**REDACTED**",
        async_redact_data=lambda data, keys: data,
    )
    fake("homeassistant.config_entries", ConfigEntry=object)
    fake("homeassistant.const", CONF_HOST="host", CONF_PASSWORD="password", CONF_USERNAME="username")
    fake("homeassistant.core", HomeAssistant=object)
    fake("homeassistant.helpers")
    fake("homeassistant.helpers.device_registry", format_mac=lambda value: value)

    package = types.ModuleType("unifi_network_plus")
    package.__path__ = [str(PKG_PATH)]
    package.RUNTIME_COORDINATOR = "coordinator"
    monkeypatch.setitem(sys.modules, "unifi_network_plus", package)
    const_spec = importlib.util.spec_from_file_location("unifi_network_plus.const", PKG_PATH / "const.py")
    const = importlib.util.module_from_spec(const_spec)
    monkeypatch.setitem(sys.modules, "unifi_network_plus.const", const)
    const_spec.loader.exec_module(const)

    spec = importlib.util.spec_from_file_location(
        "unifi_network_plus.diagnostics", PKG_PATH / "diagnostics.py"
    )
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "unifi_network_plus.diagnostics", module)
    spec.loader.exec_module(module)
    return module


def test_wan_ip_is_redacted_everywhere_in_the_snapshot(diagnostics_module) -> None:
    snapshot = {
        "wan_health": {"isp_name": "Example ISP", "wan_ip": "203.0.113.10"},
        "health": [{"subsystem": "wan", "wan_ip": "203.0.113.10", "num_user": 3}],
    }
    redacted = diagnostics_module._redact(snapshot, {})
    assert redacted["wan_health"]["wan_ip"] == "**REDACTED**"
    assert redacted["health"][0]["wan_ip"] == "**REDACTED**"
    assert redacted["wan_health"]["isp_name"] == "Example ISP"
    assert "203.0.113.10" not in str(redacted)


def test_other_ip_fields_stay_redacted(diagnostics_module) -> None:
    redacted = diagnostics_module._redact({"ip": "192.0.2.5", "connected_ip": "192.0.2.6"}, {})
    assert redacted == {"ip": "**REDACTED**", "connected_ip": "**REDACTED**"}

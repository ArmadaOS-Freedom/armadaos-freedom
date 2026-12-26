"""Expose the TB324ZC modem and its NetworkManager profile to Decky."""

import json
from pathlib import Path
import re
import subprocess
from threading import Lock
import time

from armada_apps.proc import clean_env
from wuji_sim import activate_primary, available_slots, read_slots, status_for_slots


PROFILE = "33e9e3dc-08a5-4b47-a471-2ec49621ac24"
PRIORITY = {"wifi": "900", "mobile": "500"}
BOARD = Path("/sys/firmware/devicetree/base/compatible")
NMCLI = "/usr/bin/nmcli"
MMCLI = "/usr/bin/mmcli"
IP = "/usr/sbin/ip"
SYSTEMCTL = "/usr/bin/systemctl"
BUSCTL = "/usr/bin/busctl"
QMICLI = "/usr/bin/qmicli" if Path("/usr/bin/qmicli").is_file() else "/usr/sbin/qmicli"
NM_BUS = "org.freedesktop.NetworkManager"
SIGNAL_RANGES = {
    "rsrp": (-160, -30), "rsrq": (-45, 15), "rssi": (-130, -20), "snr": (-35, 60),
}
RADIO_LABELS = {"5g": "5G", "lte": "4G", "umts": "3G", "gsm": "2G"}
CONNECTIVITY = {"1": "none", "2": "portal", "3": "limited", "4": "full"}
PROFILE_LOCK = Lock()
# TB324ZC routes the removable tray through physical slot 1 and the
# embedded SIM through physical slot 2. The UIM eUICC flag is not reliable
# on this firmware.
WUJI_SIM_TYPES = {1: "sim", 2: "esim"}
BAND_LOCK = Lock()
BAND_CACHE_SECONDS = 10
band_cache = None
DIAL_FIELDS = ("gsm.apn", "gsm.auto-config", "connection.autoconnect")


def supported_board():
    return BOARD.exists() and b"lenovo,wuji" in BOARD.read_bytes().split(b"\0")


def command(binary, *args, timeout=5):
    return subprocess.run(
        (binary, *args), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout, env=clean_env({"LC_ALL": "C.UTF-8"}),
    )


def nm(*args, timeout=5):
    result = command(NMCLI, "--escape", "no", *args, timeout=timeout)
    if result.returncode:
        raise RuntimeError("NetworkManager could not complete the operation")
    return result.stdout.strip()


def mm(*args):
    result = command(MMCLI, *args, "--output-json")
    if result.returncode:
        return {}
    return json.loads(result.stdout)


def modem(*, require_identifier=True):
    if not Path(MMCLI).is_file():
        return None
    found = []
    for path in mm("--list-modems").get("modem-list", []):
        if not re.fullmatch(r"/org/freedesktop/ModemManager1/Modem/[0-9]+", path):
            continue
        result = mm("--modem", path).get("modem", {})
        generic = result.get("generic", {})
        if (generic.get("plugin") == "qcom-soc"
                and str(generic.get("primary-port", "")).startswith("qrtr")
                and (not require_identifier or re.fullmatch(r"[a-f0-9]{40}", str(generic.get("device-identifier", ""))))):
            found.append(result)
    return found[0] if len(found) == 1 else None


def signal_measurements(groups, technology):
    # The modem can report inactive RATs with sentinel values. Prefer the
    # serving RAT, then a valid fallback such as LTE during 5G NSA.
    active = next((rat for rat, label in RADIO_LABELS.items() if label == technology), None)
    for rat in dict.fromkeys((active, *RADIO_LABELS)):
        if rat is None:
            continue
        data = {}
        for key, (minimum, maximum) in SIGNAL_RANGES.items():
            try:
                value = float((groups.get(rat) or {}).get(key))
            except (TypeError, ValueError):
                continue
            if minimum <= value <= maximum:
                data[key] = value
        if data:
            return data, RADIO_LABELS[rat]
    return {}, None


def qmi_signal_groups(report):
    rats = {"LTE": "lte", "5G": "5g", "WCDMA": "umts", "GSM": "gsm"}
    groups = {}
    current = None
    for line in report.splitlines():
        line = line.strip()
        if line.endswith(":"):
            current = rats.get(line[:-1])
            continue
        if current is None:
            continue
        match = re.fullmatch(r"([A-Z]+): '(-?\d+(?:\.\d+)?) (dBm|dB)'", line)
        if match is None:
            continue
        key, value, unit = match.groups()
        key = {"sinr": "snr"}.get(key.lower(), key.lower())
        expected_unit = "dBm" if key in {"rssi", "rsrp"} else "dB"
        if key in SIGNAL_RANGES and unit == expected_unit:
            groups.setdefault(current, {})[key] = value
    return groups


def read_signal(radio, technology):
    path = radio.get("dbus-path")
    if not path or not technology:
        return {}, None
    groups = mm("--modem", path, "--signal-get").get("modem", {}).get("signal", {})
    values, measured_technology = signal_measurements(groups, technology)
    if measured_technology == technology:
        return values, measured_technology

    qrtr = re.fullmatch(r"qrtr([0-9]+)", radio["generic"].get("primary-port", ""))
    if qrtr and Path(QMICLI).is_file():
        try:
            result = command(QMICLI, "-p", "-d", f"qrtr://{qrtr[1]}", "--nas-get-signal-info", timeout=4)
            if result.returncode == 0:
                fallback, fallback_technology = signal_measurements(qmi_signal_groups(result.stdout), technology)
                if fallback and (fallback_technology == technology or not values):
                    return fallback, fallback_technology
        except (OSError, subprocess.TimeoutExpired):
            pass
    return values, measured_technology


def sim_cards(slots, generic):
    physical = slots["slots"] if slots else {}
    primary = slots["primary"] if slots else None
    if primary is None and re.fullmatch(r"/org/freedesktop/ModemManager1/SIM/[0-9]+", generic.get("sim") or ""):
        primary = next((number for number in WUJI_SIM_TYPES if str(number) == str(generic.get("primary-sim-slot"))), None)
    cards = []
    for number, kind in WUJI_SIM_TYPES.items():
        state = physical.get(number, {}).get("state", "unknown")
        if number == primary and generic.get("state") in {"registered", "connecting", "connected", "disconnecting"}:
            state = "active"
        cards.append({"slot": number, "kind": kind, "state": state})
    return cards


def serving_bands(radio):
    global band_cache
    generic = radio["generic"]
    qrtr = re.fullmatch(r"qrtr([0-9]+)", generic.get("primary-port", ""))
    if not qrtr or not Path(QMICLI).is_file():
        return []
    identity = (radio.get("dbus-path"), generic.get("sim"), qrtr[1],
                tuple(generic.get("access-technologies") or ()))
    with BAND_LOCK:
        if band_cache and band_cache[0] == identity and time.monotonic() < band_cache[1]:
            return list(band_cache[2])
        names = {"eutran": "B", "nr5g": "n"}
        try:
            result = command(QMICLI, "-p", "-d", "qrtr://" + qrtr[1], "--nas-get-rf-band-info", timeout=4)
            bands = tuple(dict.fromkeys(
                names[radio_type] + number
                for radio_type, number in re.findall(
                    r"Active Band Class:\s+'(eutran|nr5g)-([1-9][0-9]*)'", result.stdout)
            )) if result.returncode == 0 else ()
        except (OSError, subprocess.TimeoutExpired):
            bands = ()
        band_cache = (identity, time.monotonic() + BAND_CACHE_SECONDS, bands)
        return list(bands)


def connectivity(device, family):
    path = nm("--get-values", "GENERAL.DBUS-PATH", "device", "show", device)
    if not re.fullmatch(r"/org/freedesktop/NetworkManager/Devices/[0-9]+", path):
        return None
    result = command(BUSCTL, "get-property", NM_BUS, path, NM_BUS + ".Device",
                     f"Ip{family}Connectivity")
    kind, _, state = result.stdout.strip().partition(" ")
    return CONNECTIVITY.get(state) if result.returncode == 0 and kind == "u" else None


def profile_exists():
    return PROFILE in nm("--get-values", "UUID", "connection", "show").splitlines()


def setting(field):
    return nm("--get-values", field, "connection", "show", "uuid", PROFILE)


def active_device():
    for row in nm("--terse", "--fields", "UUID,DEVICE", "connection", "show", "--active").splitlines():
        uuid, _, device = row.partition(":")
        if uuid == PROFILE and device and device != "--":
            return device
    return None


def active_profile_path():
    path = nm("--get-values", "GENERAL.DBUS-PATH", "connection", "show", "uuid", PROFILE)
    return path if re.fullmatch(r"/org/freedesktop/NetworkManager/ActiveConnection/[0-9]+", path) else None


def route_type(family, address, mobile_interface):
    result = command(IP, "-j", family, "route", "get", address)
    routes = json.loads(result.stdout) if result.returncode == 0 else []
    interface = routes[0].get("dev") if routes else None
    if not interface:
        return None
    if interface == mobile_interface:
        return "mobile"
    if (Path("/sys/class/net") / interface / "phy80211").exists():
        return "wifi"
    return "other"


def get_status():
    status = {"supported": supported_board(), "state": "unavailable"}
    if not status["supported"]:
        return status
    try:
        exists = profile_exists()
        status["preferred"] = "mobile" if exists and setting("ipv4.route-metric") == PRIORITY["mobile"] else "wifi"
        device = active_device()
        mobile_interface = nm("--get-values", "GENERAL.IP-IFACE", "device", "show", device) if device else None
        status["ipv4"] = route_type("-4", "1.1.1.1", mobile_interface)
        status["ipv6"] = route_type("-6", "2606:4700:4700::1111", mobile_interface)
        radio = modem(require_identifier=False)
        generic = radio.get("generic", {}) if radio else {}
        slots = read_slots(command, QMICLI)
        status["simCards"] = sim_cards(slots, generic)
        status["selectedSimSlot"] = slots["primary"] if slots else None
        if slots and (slots["primary"] in available_slots(slots) or slots["unassigned"]):
            status["switchableSimSlots"] = available_slots(slots)
        valid_identifier = bool(re.fullmatch(r"[a-f0-9]{40}", str(generic.get("device-identifier", ""))))
        status["canChoose"] = exists or valid_identifier
        if exists:
            status["apn"] = dial_settings()[0]
            status["autoFallback"] = status["preferred"] == "wifi" and setting("connection.autoconnect") == "yes"
        if not radio or generic.get("state") == "failed":
            sim_status = status_for_slots(slots)
            if sim_status:
                status.update(sim_status)
            elif generic.get("state-failed-reason") == "sim-missing":
                status.update(state="sim_wait", canDial=False)
            return status
        gpp = radio.get("3gpp", {})
        state = generic.get("state")
        tech = generic.get("access-technologies", []) or []
        connected = device and nm("--get-values", "GENERAL.STATE", "connection", "show", "uuid", PROFILE) == "activated"
        status.update({
            "state": "connected" if connected else {
                "locked": "locked",
                "connecting": "connecting",
                "disconnecting": "disconnecting",
                "failed": "unavailable",
            }.get(state, "disconnected"),
            "canDial": valid_identifier and state not in {"locked", "failed", "initializing", "connecting", "disconnecting"},
            "operator": None if gpp.get("operator-name") in {"--", "unknown"} else gpp.get("operator-name"),
            "technology": "5G" if "5gnr" in tech else "4G" if "lte" in tech else
                          "3G" if {"umts", "hsdpa", "hsupa", "hspa", "hspa+"}.intersection(tech) else
                          "2G" if {"gsm", "gprs", "edge"}.intersection(tech) else None,
            "registration": gpp.get("registration-state"),
            "packetService": gpp.get("packet-service-state"),
            "simSlot": generic.get("primary-sim-slot"),
        })
        if not exists and gpp.get("operator-code") == "46001":
            status["apn"] = "3gnet"
        quality = generic.get("signal-quality", {})
        try:
            signal = int(quality.get("value"))
        except (TypeError, ValueError):
            signal = -1
        if 0 <= signal <= 100:
            status["signalPercent"] = signal
            status["signalRecent"] = str(quality.get("recent")).lower() in {"yes", "true"}
        if status["technology"]:
            try:
                status["signal"], status["signalTechnology"] = read_signal(radio, status["technology"])
                status["bands"] = serving_bands(radio)
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
                pass
        if connected:
            try:
                status["mobileIpv4"] = connectivity(device, 4)
                status["mobileIpv6"] = connectivity(device, 6)
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
                pass
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        status["state"] = "unavailable"
    return status


def valid_apn(apn):
    return isinstance(apn, str) and (
        not apn or (len(apn) <= 63 and re.fullmatch(r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*", apn))
    )


def require_board():
    if not supported_board():
        raise RuntimeError("Mobile data is only configured on the TB324ZC")


def metric_options(metric4, metric6):
    return ("ipv4.route-metric", metric4, "ipv6.route-metric", metric6)


def create_profile(radio, preferred, *, temporary=False):
    if not radio:
        raise RuntimeError("The built-in cellular modem is unavailable")
    # NetworkManager's default Wi-Fi metric is 600. Keep both cellular
    # preferences on either side of it without rewriting saved Wi-Fi profiles.
    device_id = radio["generic"]["device-identifier"]
    metric = PRIORITY[preferred]
    nm("connection", "add", "save", "no" if temporary else "yes", "type", "gsm", "ifname", "*",
       "con-name", "移动通信", "connection.uuid", PROFILE,
       "connection.autoconnect", "no", "gsm.device-id", device_id,
       "gsm.auto-config", "yes", "gsm.home-only", "yes",
       "ipv4.method", "auto", "ipv6.method", "auto",
       "ipv4.routed-dns", "yes", "ipv6.routed-dns", "yes",
       *metric_options(metric, metric))


def wait_registered(*, expected_slot=None, seconds=45):
    deadline = time.monotonic() + seconds
    enabled = set()
    registered = None
    while time.monotonic() < deadline:
        radio = modem()
        path = radio.get("dbus-path") if radio else None
        generic = radio.get("generic", {}) if radio else {}
        gpp = radio.get("3gpp", {}) if radio else {}
        state = generic.get("state")
        sim = generic.get("sim", "")
        if (path and (expected_slot is None or str(generic.get("primary-sim-slot")) == str(expected_slot))
                and re.fullmatch(r"/org/freedesktop/ModemManager1/SIM/[0-9]+", sim or "")
                and state in {"registered", "connected"}
                and gpp.get("registration-state") in {"home", "roaming"}
                and gpp.get("packet-service-state") == "attached"):
            identity = (path, sim, generic.get("primary-sim-slot"))
            if registered == identity:
                return radio
            registered = identity
        else:
            registered = None
            if state in {"locked", "failed"}:
                break
            if state == "disabled" and path not in enabled:
                command(MMCLI, "--modem", path, "--timeout=12", "--enable", timeout=15)
                enabled.add(path)
        time.sleep(1)
    raise RuntimeError("The modem has not registered on its mobile network")


def modify_profile(*changes, temporary=False):
    options = ("--temporary",) if temporary else ()
    return nm("connection", "modify", *options, "uuid", PROFILE, *changes)


def dial_options(values):
    return tuple(item for pair in zip(DIAL_FIELDS, values, strict=True) for item in pair)


def dial_settings():
    apn, auto_config, autoconnect = (setting(field) for field in DIAL_FIELDS)
    return ("" if apn == "--" else apn, auto_config, autoconnect)


def activate_mobile_profile(radio, apn, *, temporary, autoconnect=None):
    created = not profile_exists()
    if created:
        create_profile(radio, "wifi", temporary=True)
    previous = dial_settings()
    saved_autoconnect = previous[2] if autoconnect is None else autoconnect
    candidate = (apn, "no" if apn else "yes", "no")
    try:
        modify_profile(*dial_options(candidate), temporary=True)
        nm("--wait", "45", "connection", "up", "uuid", PROFILE, timeout=50)
        if not active_profile_path() or setting("GENERAL.STATE") != "activated":
            raise RuntimeError("The mobile profile did not activate")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        current = dial_settings()
        if current not in (previous, candidate):
            raise RuntimeError("Mobile settings changed during this connection attempt") from error
        try:
            session = active_profile_path()
            if session:
                nm("--wait", "20", "connection", "down", "apath", session, timeout=25)
        finally:
            current = dial_settings()
            # Deleting an existing profile would also delete its saved keyfile.
            if created and current in (previous, candidate):
                nm("connection", "delete", "uuid", PROFILE)
            elif not created and current == candidate:
                modify_profile(*dial_options(previous), temporary=True)
        raise
    if dial_settings() != candidate:
        raise RuntimeError("Mobile settings changed during this connection attempt")
    try:
        modify_profile(*dial_options((apn, candidate[1], saved_autoconnect)), temporary=temporary)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("Mobile data is connected, but the settings could not be saved") from error


def set_dial(connected, apn, *, sim_slot=None, temporary=False):
    require_board()
    if type(connected) is not bool or not valid_apn(apn):
        raise ValueError("Invalid mobile dial request")
    if sim_slot is not None and (type(sim_slot) is not int or not 1 <= sim_slot <= 5):
        raise ValueError("Invalid SIM slot")
    with PROFILE_LOCK:
        if connected:
            if active_device() or (profile_exists() and active_profile_path()):
                return
            if nm("radio", "wwan") != "enabled":
                nm("radio", "wwan", "on")
            radio = modem(require_identifier=False)
            generic = radio.get("generic", {}) if radio else {}
            sim = generic.get("sim", "") or ""
            if sim_slot is not None or not re.fullmatch(r"/org/freedesktop/ModemManager1/SIM/[0-9]+", sim):
                # A failed ModemManager object may outlive a SIM insertion.
                # Refresh discovery only during an explicit dial attempt.
                if len(mm("--list-modems").get("modem-list", [])) > (1 if radio else 0):
                    raise RuntimeError("Another modem is present")
                newly_selected = activate_primary(command, QMICLI, sim_slot)
                if newly_selected or generic.get("state") == "failed" or (radio and not generic.get("sim")):
                    restart_modem_manager()
            activate_mobile_profile(wait_registered(), apn, temporary=temporary)
        elif profile_exists():
            modify_profile("connection.autoconnect", "no", temporary=temporary)
            if active_device():
                nm("--wait", "20", "connection", "down", "uuid", PROFILE, timeout=25)


def restart_modem_manager():
    result = command(SYSTEMCTL, "restart", "ModemManager.service", timeout=20)
    if result.returncode:
        raise RuntimeError("ModemManager could not reopen the selected SIM")


class SimSwitchError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def set_sim_slot(slot, *, temporary=False):
    require_board()
    if type(slot) is not int or slot not in WUJI_SIM_TYPES:
        raise ValueError("Invalid SIM slot")
    with PROFILE_LOCK:
        slots = read_slots(command, QMICLI, fresh=True)
        available = available_slots(slots)
        if slot not in available:
            raise SimSwitchError("unavailable")
        previous_slot = slots["primary"]
        if previous_slot == slot:
            return
        if not slots["unassigned"] and previous_slot not in available:
            raise SimSwitchError("unavailable")
        radio = modem(require_identifier=False)
        if len(mm("--list-modems").get("modem-list", [])) > (1 if radio else 0):
            raise SimSwitchError("unavailable")
        previous = dial_settings() if profile_exists() else None
        session = active_profile_path() if previous is not None else None
        restore_connection = bool(session or (previous and previous[2] == "yes"))
        changed = False
        selected = False
        try:
            if previous and previous[2] == "yes":
                modify_profile("connection.autoconnect", "no", temporary=True)
            if session:
                nm("--wait", "20", "connection", "down", "apath", session, timeout=25)
            changed = True
            activate_primary(command, QMICLI, slot, replace=previous_slot)
            selected = True
            restart_modem_manager()
            target = wait_registered(expected_slot=slot, seconds=30)
            autoconnect = previous[2] if previous else "no"
            if restore_connection:
                activate_mobile_profile(target, "", temporary=temporary, autoconnect=autoconnect)
            elif previous:
                modify_profile(*dial_options(("", "yes", autoconnect)), temporary=temporary)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            try:
                if previous_slot is None and changed:
                    if previous:
                        modify_profile(*dial_options(previous), temporary=True)
                elif changed:
                    current = read_slots(command, QMICLI, fresh=True)
                    if not current or current["endpoint"] != slots["endpoint"]:
                        raise RuntimeError("The modem changed while restoring the previous SIM")
                    current_slot = current["primary"]
                    if current_slot not in (previous_slot, slot, None):
                        raise RuntimeError("The primary SIM changed outside the switch")
                    session = active_profile_path() if previous and profile_exists() else None
                    if session:
                        nm("--wait", "20", "connection", "down", "apath", session, timeout=25)
                    if current_slot != previous_slot:
                        activate_primary(command, QMICLI, previous_slot, replace=slot)
                    restart_modem_manager()
                if restore_connection and previous_slot is not None and not active_device():
                    original = wait_registered(expected_slot=previous_slot)
                    activate_mobile_profile(original, previous[0], temporary=True, autoconnect=previous[2])
                if previous and (previous_slot is not None or not changed):
                    modify_profile(*dial_options(previous), temporary=True)
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as recovery_error:
                raise SimSwitchError("restore_failed") from recovery_error
            if previous_slot is None:
                raise SimSwitchError("registration_failed") from error
            raise SimSwitchError("restored" if selected else "activation_failed") from error


def set_auto_fallback(enabled, *, temporary=False):
    require_board()
    if type(enabled) is not bool:
        raise ValueError("Invalid automatic mobile data setting")
    with PROFILE_LOCK:
        exists = profile_exists()
        if not enabled:
            if not exists or setting("connection.autoconnect") != "yes":
                return
            session = active_profile_path()
            modify_profile("connection.autoconnect", "no", temporary=temporary)
            if session:
                try:
                    nm("--wait", "20", "connection", "down", "apath", session, timeout=25)
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    modify_profile("connection.autoconnect", "yes", temporary=temporary)
                    raise
            return
        if exists and setting("ipv4.route-metric") == PRIORITY["mobile"]:
            raise RuntimeError("Select Wi-Fi priority before enabling fallback")
        if active_device():
            modify_profile("connection.autoconnect", "yes", temporary=temporary)
            return
        apn = dial_settings()[0] if exists else ""
        activate_mobile_profile(wait_registered(), apn, temporary=temporary, autoconnect="yes")


def set_priority(preferred, *, temporary=False):
    require_board()
    if not isinstance(preferred, str) or preferred not in PRIORITY:
        raise ValueError("Invalid network preference")
    with PROFILE_LOCK:
        if not profile_exists():
            create_profile(modem(), preferred, temporary=temporary)
            return
        current = (setting("ipv4.route-metric"), setting("ipv6.route-metric"))
        metric = PRIORITY[preferred]
        if current == (metric, metric):
            return
        device = active_device()
        session = active_profile_path() if device else None
        if device:
            if (not session
                    or nm("--get-values", "GENERAL.CON-PATH", "device", "show", device) != session):
                raise RuntimeError("The active mobile connection changed")
            # device modify applies only these fields and uses the current
            # applied-connection version for NetworkManager's Reapply call.
            nm("--wait", "10", "device", "modify", device, *metric_options(metric, metric), timeout=13)
            if active_profile_path() != session:
                raise RuntimeError("The active mobile connection changed")
        try:
            modify_profile(*metric_options(metric, metric), temporary=temporary)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            if session and active_profile_path() == session:
                nm("--wait", "10", "device", "modify", device, *metric_options(*current), timeout=13)
            raise

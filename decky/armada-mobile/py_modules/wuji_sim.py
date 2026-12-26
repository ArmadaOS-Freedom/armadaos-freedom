"""Read the internal modem slots when ModemManager has no usable SIM object."""

import re
import subprocess
from threading import Lock
import time


LOOKUP = "/usr/bin/qrtr-lookup"
LOCK = Lock()
cache = None


def internal_node(command):
    services = {}
    report = command(LOOKUP)
    if report.returncode:
        return None
    for line in report.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 5 and all(field.isdecimal() for field in fields[:5]):
            service, _, _, node, _ = map(int, fields[:5])
            services.setdefault(node, set()).add(service)
    matches = [node for node, ids in services.items() if {2, 3, 11}.issubset(ids)]
    return matches[0] if len(matches) == 1 else None


def slot_details(slots, cards):
    primary = re.search(r"(?im)^[ \t]*Primary GW:[ \t]*slot '([1-5])', application '[1-9]'", cards)
    primary_logical = int(primary[1]) if primary else None
    unassigned = bool(re.search(r"(?im)^[ \t]*Primary GW:[ \t]*session doesn't exist[ \t]*$", cards))
    card_slots = re.split(r"(?im)^[ \t]*Slot \[([1-5])\]:[ \t]*$", cards)
    by_logical = dict(zip(card_slots[1::2], card_slots[2::2], strict=True))
    physical_slots = re.split(r"(?im)^[ \t]*Physical slot ([1-5]):[ \t]*$", slots)
    found = {}
    for physical, fields in zip(physical_slots[1::2], physical_slots[2::2], strict=True):
        logical = re.search(r"(?im)^[ \t]*Logical slot:[ \t]*([1-5])[ \t]*$", fields)
        physical_state = re.search(
            r"(?im)^[ \t]*(?:Physical )?Card status:[ \t]*'?(absent|present)'?[ \t]*$", fields)
        if physical_state and physical_state[1].lower() == "absent":
            found[int(physical)] = {"state": "absent"}
            continue
        detected = bool(physical_state and physical_state[1].lower() == "present")
        if logical is None:
            found[int(physical)] = {"state": "detected" if detected else "unknown"}
            continue
        header, *apps = re.split(r"(?im)^[ \t]*Application \[([1-9])\]:[ \t]*$",
                                 by_logical.get(logical[1], ""))
        state = re.search(r"(?im)^[ \t]*Card state:[ \t]*'([^']+)'[ \t]*$", header)
        item = {"state": "detected" if detected else "unknown", "logical": int(logical[1])}
        found[int(physical)] = item
        if not state:
            continue
        if state[1] == "absent" and not detected:
            item["state"] = "absent"
        elif state[1] == "present":
            item["state"] = "detected"
            candidates = []
            for app in apps[1::2]:
                if not re.search(r"(?im)^[ \t]*Application type:[ \t]*'usim(?: \(\d+\))?'[ \t]*$", app):
                    continue
                if re.search(r"(?im)^[ \t]*Application state:[ \t]*'(?:pin1-or-upin-pin-required|pin1-required|puk1-required|blocked)'", app):
                    item["state"] = "locked"
                    continue
                if not re.search(r"(?im)^[ \t]*Application state:[ \t]*'(?:ready|detected)'[ \t]*$", app):
                    continue
                aid = re.search(r"(?im)^[ \t]*Application ID:[ \t]*\n[ \t]*"
                                r"([a-f0-9]{2}(?::[a-f0-9]{2}){6,15})[ \t]*$", app)
                if aid:
                    candidates.append(aid[1])
            if len(candidates) == 1 and item["state"] != "locked":
                item.update(state="available", aid=candidates[0])
    primary_slot = next((number for number, data in found.items()
                         if data.get("logical") == primary_logical), None) if primary else None
    return {"slots": found, "primary": primary_slot, "unassigned": unassigned}


def read_slots(command, qmicli, *, fresh=False):
    global cache
    with LOCK:
        if not fresh and cache and time.monotonic() < cache[0]:
            return cache[1]
        snapshot = None
        try:
            node = internal_node(command)
            if node is not None:
                endpoint = f"qrtr://{node}"
                slots = command(qmicli, "-d", endpoint, "--uim-get-slot-status", timeout=8)
                cards = command(qmicli, "-d", endpoint, "--uim-get-card-status", timeout=8)
                if not slots.returncode and not cards.returncode:
                    snapshot = slot_details(slots.stdout, cards.stdout)
                    snapshot["endpoint"] = endpoint
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        cache = (time.monotonic() + 3, snapshot)
        return snapshot


def available_slots(snapshot):
    if not snapshot:
        return []
    return sorted(slot for slot, card in snapshot["slots"].items() if card["state"] == "available")


def status_for_slots(snapshot):
    if not snapshot or not snapshot["slots"]:
        return {}
    available = available_slots(snapshot)
    states = {card["state"] for card in snapshot["slots"].values()}
    if states == {"absent"}:
        return {"state": "no_sim", "canDial": False}
    if snapshot["primary"] in available:
        return {"state": "disconnected", "canDial": True, "simChoices": [snapshot["primary"]]}
    if available and snapshot["unassigned"]:
        return {"state": "disconnected", "canDial": True, "simChoices": available}
    if "locked" in states:
        return {"state": "locked", "canDial": False}
    if states.intersection({"available", "detected"}):
        return {"state": "sim_wait", "canDial": False}
    return {}



def activate_primary(command, qmicli, requested_slot, *, replace=None):
    snapshot = read_slots(command, qmicli, fresh=True)
    if not snapshot:
        raise RuntimeError("The modem did not report its SIM slots")
    primary = snapshot["primary"]
    choices = available_slots(snapshot)
    if primary in choices and requested_slot in (None, primary):
        return False
    if not snapshot["unassigned"] and (replace is None or primary != replace):
        raise RuntimeError("The modem already has a different primary SIM")
    slot = choices[0] if requested_slot is None and len(choices) == 1 else requested_slot
    if slot not in choices:
        raise RuntimeError("Choose a SIM slot with an available card")

    def qmi(operation, timeout=10):
        result = command(qmicli, "-d", snapshot["endpoint"], operation, timeout=timeout)
        if result.returncode:
            protocol = re.search(r"QMI protocol error \(\d+\): '[a-zA-Z0-9]+'", result.stderr or "")
            raise RuntimeError(protocol[0] if protocol else "The modem rejected the SIM request")
        return result.stdout

    shutdown = r"(?im)^[ \t]*Mode:[ \t]*'shutting-down'[ \t]*$"
    if re.search(shutdown, qmi("--dms-get-operating-mode")):
        time.sleep(5)
        if re.search(shutdown, qmi("--dms-get-operating-mode")):
            qmi("--dms-set-operating-mode=online", timeout=17)
            time.sleep(2)

    current = read_slots(command, qmicli, fresh=True)
    if not current or current["endpoint"] != snapshot["endpoint"]:
        raise RuntimeError("The modem changed while preparing to dial")
    if current["primary"] == slot:
        return False
    if slot not in available_slots(current):
        raise RuntimeError("The selected SIM is no longer available")
    if replace is not None and current["primary"] == replace:
        qmi("--uim-change-provisioning-session=session-type=primary-gw-provisioning,activate=no", timeout=17)
        current = read_slots(command, qmicli, fresh=True)
        if not current or current["endpoint"] != snapshot["endpoint"]:
            raise RuntimeError("The modem changed while releasing the original SIM")
    if not current["unassigned"] or slot not in available_slots(current):
        raise RuntimeError("The selected SIM is no longer available")
    aid = current["slots"][slot]["aid"]
    qmi("--uim-change-provisioning-session=session-type=primary-gw-provisioning,"
        f"activate=yes,slot={slot},aid={aid}", timeout=17)
    deadline = time.monotonic() + 32
    while time.monotonic() < deadline:
        current = read_slots(command, qmicli, fresh=True)
        if current and current["endpoint"] == snapshot["endpoint"] and current["primary"] == slot:
            return True
        time.sleep(2)
    raise RuntimeError("The selected SIM did not become the primary SIM")

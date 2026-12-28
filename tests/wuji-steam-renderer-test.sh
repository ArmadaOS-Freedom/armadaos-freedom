#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
name=95_armada_wuji_steam_webhelper.conf
unit=usr-share-drirc.d-${name}.mount
system="$root/system_files"

python3 -B - "$system" "$unit" "$name" <<'PY'
from configparser import ConfigParser
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

system, unit, filename = Path(sys.argv[1]), *sys.argv[2:]
config = ConfigParser()
with (system / 'usr/lib/systemd/system' / unit).open(encoding='utf-8') as stream:
    config.read_file(stream)
assert config['Unit']['ConditionFirmware'] == 'device-tree-compatible(lenovo,wuji)'
assert 'sddm.service' in config['Unit']['Before'].split()
sddm = ConfigParser()
with (system / 'usr/lib/systemd/system/sddm.service.d/35-armada-wuji-steam-renderer.conf').open(encoding='utf-8') as stream:
    sddm.read_file(stream)
assert sddm['Unit']['Wants'].split() == [unit]
assert config['Mount']['What'] == f'/usr/share/armada/drirc.d/{filename}'
assert config['Mount']['Where'] == f'/usr/share/drirc.d/{filename}'
assert config['Mount']['Type'] == 'none'
assert set(config['Mount']['Options'].split(',')) == {'bind', 'ro'}

# Other devices see a valid, empty Mesa drop-in, never the live rule.
placeholder = ET.parse(system / config['Mount']['Where'].lstrip('/')).getroot()
assert placeholder.tag == 'driconf' and not list(placeholder)

# On Wuji the rule must match only Mesa's msm loader and Steam's UI executable.
rule = ET.parse(system / config['Mount']['What'].lstrip('/')).getroot()
assert rule.tag == 'driconf'
device, = list(rule)
assert device.tag == 'device' and device.attrib == {'driver': 'loader', 'kernel_driver': 'msm'}
app, = list(device)
assert app.tag == 'application' and app.get('executable') == 'steamwebhelper'
assert set(app.attrib) == {'name', 'executable'}
option, = list(app)
assert option.tag == 'option' and option.attrib == {'name': 'dri_driver', 'value': 'zink'}
PY

printf '%s\n' 'Wuji Steam renderer rule, model scope, and boot hookup passed'

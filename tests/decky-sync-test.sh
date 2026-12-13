#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SYNC="$ROOT/system_files/usr/lib/decky-loader/armada-decky-sync"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }

mkdir -p "$WORK/bin" "$WORK/bundled/preview" "$WORK/homebrew/services" "$WORK/plugins" "$WORK/channel/updates"
cp "$ROOT/system_files/usr/lib/armada/updates/decky_release.py" "$WORK/channel/updates/"
sed "s|/var/home/armada/.local/share/Steam/steamui|$WORK/ui|" \
    "$ROOT/system_files/usr/lib/armada/updates/decky_ui.py" > "$WORK/channel/updates/decky_ui.py"
cat > "$WORK/channel/updates/decky_channel.py" <<'PY'
import os
import sys

channel = os.environ.get("ARMADA_TEST_CHANNEL", "stable")
if channel == "unavailable":
    sys.exit(1)
print(channel)
PY
cat > "$WORK/bin/chcon" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "$WORK/bin/chcon"

sed \
    -e "s|flock -w 30|flock -w 1|" \
    -e "s|user_name=armada|user_name=$(id -un)|" \
    -e "s|homebrew=\"/var/home/\${user_name}/homebrew\"|homebrew=\"$WORK/homebrew\"|" \
    -e "s|loader_root=/usr/share/decky-loader|loader_root=$WORK/bundled|" \
    -e "s|PYTHONPATH=/usr/lib/armada|PYTHONPATH=$WORK/channel|" \
    -e "s|src=/usr/share/decky-plugins|src=$WORK/plugins|" \
    -e "s|plugin_seed=/usr/lib/decky-loader/armada-plugin-seed.py|plugin_seed=$ROOT/system_files/usr/lib/decky-loader/armada-plugin-seed.py|" \
    -e "s|update_lock=/run/lock/armada-update.lock|update_lock=$WORK/armada-update.lock|" \
    -e "s|update_state=/var/lib/armada/updates/decky|update_state=$WORK/update-state|" \
    "$SYNC" > "$WORK/sync"
chmod +x "$WORK/sync"

run_case() {
    local name=$1 channel=$2 installed=$3 bundled=$4 expected=$5
    local bundle_dir="$WORK/bundled"
    if [[ "$channel" == preview ]]; then
        bundle_dir="$bundle_dir/preview"
    fi
    printf '%s\n' "$installed" > "$WORK/homebrew/services/.loader.version"
    printf 'installed %s\n' "$installed" > "$WORK/homebrew/services/PluginLoader"
    chmod +x "$WORK/homebrew/services/PluginLoader"
    write_bundle "$bundle_dir" "$bundled"

    ARMADA_TEST_CHANNEL="$channel" PATH="$WORK/bin:$PATH" "$WORK/sync"
    actual=$(<"$WORK/homebrew/services/.loader.version")
    [[ "$actual" == "$expected" ]] ||
        fail "$name: expected $expected, got $actual"
    actual=$(<"$WORK/homebrew/services/PluginLoader")
    if [[ "$expected" == "$bundled" && "$installed" != "$bundled" ]]; then
        [[ "$actual" == "bundled $bundled" ]] ||
            fail "$name: expected bundled loader, got $actual"
    else
        [[ "$actual" == "installed $installed" ]] ||
            fail "$name: expected installed loader, got $actual"
    fi
}

write_bundle() {
    local dir=$1 version=$2
    printf '%s\n' "$version" > "$dir/.loader.version"
    printf 'bundled %s\n' "$version" > "$dir/PluginLoader"
    chmod +x "$dir/PluginLoader"
}

run_case stable-replaces-newer-preview stable v3.9.0-pre1 v3.2.8 v3.2.8
run_case preview-preserves-newer-stable preview v3.9.0 v3.2.8-pre1 v3.9.0
run_case newer-preview-replaces-stable preview v3.9.0 v3.10.0-pre1 v3.10.0-pre1
run_case preview-repairs-invalid-marker preview invalid v3.2.8-pre1 v3.2.8-pre1
run_case older-release-preserves-newer stable v3.2.9 v3.2.8 v3.2.9
run_case newer-release-replaces-older stable v3.2.8 v3.2.9 v3.2.9
run_case older-preview-preserves-newer preview v3.2.8-pre2 v3.2.8-pre1 v3.2.8-pre2
run_case newer-preview-replaces-older preview v3.2.8-pre1 v3.2.8-pre2 v3.2.8-pre2
run_case equal-version-preserves-loader stable v3.2.8 v3.2.8 v3.2.8

mkdir -p "$WORK/ui" "$WORK/bundled/compat-vite"
write_bundle "$WORK/bundled/compat-vite" v4.0.0-pre2
printf '<script type="module"></script>' > "$WORK/ui/index.html"
printf 'export default {}' > "$WORK/ui/library.js"
PATH="$WORK/bin:$PATH" "$WORK/sync"
[[ "$(<"$WORK/homebrew/services/.loader.version")" == v4.0.0-pre2 ]] || fail 'Vite migration failed'
printf 'webpackChunksteamui' > "$WORK/ui/library.js"
PATH="$WORK/bin:$PATH" "$WORK/sync"
[[ "$(<"$WORK/homebrew/services/.loader.version")" == v4.0.0-pre2 ]] || fail 'partially replaced UI switched Loader'
printf '<script src="library.js"></script>' > "$WORK/ui/index.html"
PATH="$WORK/bin:$PATH" "$WORK/sync"
[[ "$(<"$WORK/homebrew/services/.loader.version")" == v3.2.8 ]] || fail 'webpack rollback failed'
rm -f "$WORK/ui/index.html" "$WORK/ui/library.js"

write_plugin() {
    local dir=$1 name=$2 version=$3 marker
    marker=${4:-$name-$version}
    mkdir -p "$dir/dist"
    printf '{"name":"%s","version":"%s"}\n' "$name" "$version" >"$dir/package.json"
    printf '{"name":"%s"}\n' "$name" >"$dir/plugin.json"
    printf 'main:%s\n' "$marker" >"$dir/main.py"
    printf 'js:%s\n' "$marker" >"$dir/dist/index.js"
}

reset_plugins() {
    rm -rf "$WORK/plugins" "$WORK/homebrew/plugins" "$WORK/homebrew/settings"
    mkdir -p "$WORK/plugins" "$WORK/homebrew/settings"
}

sync_plugins() {
    printf 'v3.2.8\n' >"$WORK/homebrew/services/.loader.version"
    printf 'installed v3.2.8\n' >"$WORK/homebrew/services/PluginLoader"
    chmod +x "$WORK/homebrew/services/PluginLoader"
    printf 'v3.2.8\n' >"$WORK/bundled/.loader.version"
    printf 'bundled v3.2.8\n' >"$WORK/bundled/PluginLoader"
    chmod +x "$WORK/bundled/PluginLoader"
    PATH="$WORK/bin:$PATH" "$WORK/sync"
}

assert_exists() { [[ -e "$1" ]] || fail "missing file: $1"; }

assert_content() {
    assert_exists "$1"
    local actual
    actual=$(<"$1")
    [[ "$actual" == "$2" ]] || fail "unexpected content in $1: $actual"
}

settings="$WORK/homebrew/settings/loader.json"
version_file="$WORK/homebrew/services/.loader.version"
binary="$WORK/homebrew/services/PluginLoader"

assert_branch() {
    python3 - "$settings" "$1" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    data = json.load(stream)
branch = data["branch"]
assert type(branch) is int and branch == int(sys.argv[2]), data
PY
}

reset_plugins
rm -f "$binary" "$version_file"
write_bundle "$WORK/bundled" v3.2.8
write_bundle "$WORK/bundled/preview" v3.3.1-pre1

# A new preview install uses the packaged preview pair and seeds native branch 1.
ARMADA_TEST_CHANNEL=preview PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$version_file" v3.3.1-pre1
assert_content "$binary" 'bundled v3.3.1-pre1'
assert_branch 1

# An older bundled preview must not replace its promoted stable release.
printf 'v3.3.1\n' > "$version_file"
printf 'native promoted v3.3.1\n' > "$binary"
ARMADA_TEST_CHANNEL=preview PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$version_file" v3.3.1
assert_content "$binary" 'native promoted v3.3.1'
assert_branch 1
preview_settings='{"branch":1,"language":"zh-CN","plugins":{"demo":true}}'
printf '%s\n' "$preview_settings" > "$settings"
write_plugin "$WORK/plugins/channel-test" channel-test 0.1.0
for unknown in unavailable invalid; do
    ARMADA_TEST_CHANNEL="$unknown" PATH="$WORK/bin:$PATH" "$WORK/sync"
    assert_content "$version_file" v3.3.1
    assert_content "$binary" 'native promoted v3.3.1'
    assert_content "$settings" "$preview_settings"
done
assert_exists "$WORK/homebrew/plugins/channel-test/plugin.json"

# Cold boot waits for an authoritative channel before seeding the loader.
rm -f "$binary" "$version_file" "$settings"
if ARMADA_TEST_CHANNEL=unavailable PATH="$WORK/bin:$PATH" "$WORK/sync"; then
    fail "fresh setup did not request retry when the channel was unavailable"
else
    [[ $? == 75 ]] || fail "fresh setup returned an unexpected failure"
fi
[[ ! -e "$binary" && ! -e "$version_file" && ! -e "$settings" ]] ||
    fail "fresh setup chose an unverified track"
ARMADA_TEST_CHANNEL=preview PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$binary" 'bundled v3.3.1-pre1'
assert_branch 1

printf '%s\n' "$preview_settings" > "$settings"
ARMADA_TEST_CHANNEL=stable PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$version_file" v3.2.8
assert_content "$binary" 'bundled v3.2.8'
assert_branch 0
python3 - "$settings" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    assert json.load(stream) == {"branch": 0, "language": "zh-CN", "plugins": {"demo": True}}
PY
before=$(stat -c '%i %y' "$settings")
ARMADA_TEST_CHANNEL=invalid PATH="$WORK/bin:$PATH" "$WORK/sync"
after=$(stat -c '%i %y' "$settings")
[[ "$before" == "$after" ]] || fail "already aligned Decky settings were rewritten"

# The actual service pre-start path must update the native channel even during
# an install's pending journal and while the parent owns the update lock.
dropin="$ROOT/system_files/usr/lib/systemd/system/plugin_loader.service.d/50-armada-decky-channel.conf"
grep -Fqx 'ExecStartPre=-/usr/lib/decky-loader/armada-decky-sync --loader-start' "$dropin" ||
    fail "Decky service does not run channel sync before launch"
printf '%s\n' "$preview_settings" > "$settings"
mkdir -p "$WORK/update-state"
printf 'sentinel\n' > "$WORK/update-state/pending.json"
(
    flock -x 9
    ARMADA_TEST_CHANNEL=stable PATH="$WORK/bin:$PATH" "$WORK/sync" --loader-start
) 9>"$WORK/armada-update.lock"
assert_branch 0
assert_content "$version_file" v3.2.8
assert_content "$binary" 'bundled v3.2.8'
assert_content "$WORK/update-state/pending.json" sentinel
ARMADA_TEST_CHANNEL=unavailable PATH="$WORK/bin:$PATH" "$WORK/sync" --loader-start
assert_branch 0
ARMADA_TEST_CHANNEL=preview PATH="$WORK/bin:$PATH" "$WORK/sync" --loader-start
assert_branch 1
assert_content "$binary" 'bundled v3.2.8'
rm -f "$WORK/update-state/pending.json"

# An incomplete image preview pair preserves the installed loader. A fresh install
# can boot with the stable pair and adopt preview when a complete pair appears.
rm -f "$WORK/bundled/preview/.loader.version"
printf 'v3.3.1\n' > "$version_file"
printf 'native v3.3.1\n' > "$binary"
ARMADA_TEST_CHANNEL=preview PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$binary" 'native v3.3.1'
assert_branch 1
rm -f "$binary" "$version_file"
ARMADA_TEST_CHANNEL=preview PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$version_file" v3.2.8
assert_content "$binary" 'bundled v3.2.8'
write_bundle "$WORK/bundled/preview" v3.3.1-pre1
ARMADA_TEST_CHANNEL=preview PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$binary" 'bundled v3.3.1-pre1'

printf 'invalid JSON\n' > "$settings"
PATH="$WORK/bin:$PATH" "$WORK/sync" 2>"$WORK/settings.err"
assert_content "$settings" 'invalid JSON'
grep -q 'cannot update Decky branch' "$WORK/settings.err" || fail "malformed Decky settings were not reported"
rm -f "$settings"
printf '{"branch":1,"outside":true}\n' > "$WORK/settings-target"
ln -s "$WORK/settings-target" "$settings"
PATH="$WORK/bin:$PATH" "$WORK/sync" 2>"$WORK/settings.err"
[[ -L "$settings" ]] || fail "symlinked Decky settings were replaced"
assert_content "$WORK/settings-target" '{"branch":1,"outside":true}'

reset_plugins
write_plugin "$WORK/plugins/demo" demo 0.1.0
sync_plugins
assert_branch 0
for file in package.json plugin.json main.py dist/index.js; do
    assert_exists "$WORK/homebrew/plugins/demo/${file}"
done
assert_content "$WORK/homebrew/plugins/demo/package.json" '{"name":"demo","version":"0.1.0"}'

# Old mirror-only script reverts the installed 0.3.0 to bundled 0.1.0: expected first red failure.
printf '{"name":"demo","version":"0.3.0"}\n' >"$WORK/homebrew/plugins/demo/package.json"
printf 'main:user newer\n' >"$WORK/homebrew/plugins/demo/main.py"
printf 'user note\n' >"$WORK/homebrew/plugins/demo/USER-NOTE.txt"
sync_plugins
assert_content "$WORK/homebrew/plugins/demo/package.json" '{"name":"demo","version":"0.3.0"}'
assert_content "$WORK/homebrew/plugins/demo/main.py" 'main:user newer'
assert_content "$WORK/homebrew/plugins/demo/USER-NOTE.txt" 'user note'

reset_plugins
write_plugin "$WORK/plugins/other" other 0.1.0 first
sync_plugins
printf 'main:user edit\n' >"$WORK/homebrew/plugins/other/main.py"
printf 'user extra\n' >"$WORK/homebrew/plugins/other/user-extra.txt"
write_plugin "$WORK/plugins/other" other 0.1.0 changed
sync_plugins
assert_content "$WORK/homebrew/plugins/other/package.json" '{"name":"other","version":"0.1.0"}'
assert_content "$WORK/homebrew/plugins/other/main.py" 'main:user edit'
assert_content "$WORK/homebrew/plugins/other/user-extra.txt" 'user extra'

reset_plugins
write_plugin "$WORK/plugins/auto" auto 0.1.0 first
sync_plugins
write_plugin "$WORK/plugins/auto" auto 0.1.0 second
sync_plugins
assert_content "$WORK/homebrew/plugins/auto/main.py" 'main:second'
before=$(stat -c '%i %y' "$WORK/homebrew/plugins/auto/main.py")
sync_plugins
after=$(stat -c '%i %y' "$WORK/homebrew/plugins/auto/main.py")
[[ "$before" == "$after" ]] || fail "idempotent sync rewrote unchanged main.py"

# Reproduce an OTA from the old plain-string receipts after Decky chmods both copies.
reset_plugins
write_plugin "$WORK/plugins/decky-mode" decky-mode 0.1.0 old
write_plugin "$WORK/plugins/edited-mode" edited-mode 0.1.0 old
sync_plugins
python3 - "$WORK/homebrew/settings/armada-plugin-seed.json" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
state = json.loads(path.read_text())
path.write_text(json.dumps({name: state[name] for name in ('decky-mode', 'edited-mode')}))
PY
find "$WORK/homebrew/plugins/decky-mode" "$WORK/homebrew/plugins/edited-mode" -type f -exec chmod 0755 {} +
printf 'main:user edit\n' > "$WORK/homebrew/plugins/edited-mode/main.py"
write_plugin "$WORK/plugins/decky-mode" decky-mode 0.1.0 new
write_plugin "$WORK/plugins/edited-mode" edited-mode 0.1.0 new
sync_plugins
assert_content "$WORK/homebrew/plugins/decky-mode/main.py" 'main:new'
assert_content "$WORK/homebrew/plugins/edited-mode/main.py" 'main:user edit'

# Bundles can include executable files alongside nonexecutable data files.
reset_plugins
write_plugin "$WORK/plugins/mixed-mode" mixed-mode 0.1.0 old
chmod 0755 "$WORK/plugins/mixed-mode/main.py"
sync_plugins
find "$WORK/homebrew/plugins/mixed-mode" -type f -exec chmod 0755 {} +
write_plugin "$WORK/plugins/mixed-mode" mixed-mode 0.1.0 new
sync_plugins
assert_content "$WORK/homebrew/plugins/mixed-mode/main.py" 'main:new'
find "$WORK/homebrew/plugins/mixed-mode" -type f -exec chmod 0755 {} +
before=$(stat -c '%i %a' "$WORK/homebrew/plugins/mixed-mode/main.py")
sync_plugins
after=$(stat -c '%i %a' "$WORK/homebrew/plugins/mixed-mode/main.py")
[[ "$before" == "$after" ]] || fail "sync recopied the current Decky-normalized bundle"

# A retained image lets a legacy receipt prove a bundle with mixed file modes.
reset_plugins
write_plugin "$WORK/retained/mixed-legacy" mixed-legacy 0.1.0 old
chmod 0755 "$WORK/retained/mixed-legacy/main.py"
mkdir -p "$WORK/homebrew/plugins"
cp -a "$WORK/retained/mixed-legacy" "$WORK/homebrew/plugins/"
find "$WORK/homebrew/plugins/mixed-legacy" -type f -exec chmod 0755 {} +
write_plugin "$WORK/plugins/mixed-legacy" mixed-legacy 0.1.0 new
python3 - "$ROOT/system_files/usr/lib/decky-loader/armada-plugin-seed.py" "$WORK" <<'PY'
import runpy
import sys
from pathlib import Path

seed = runpy.run_path(sys.argv[1])
work = Path(sys.argv[2])
name = 'mixed-legacy'
retained = work / 'retained'
state = {name: seed['tree_digest'](retained / name)}
seed['sync_plugin'](name, work / 'plugins' / name, work / 'homebrew/plugins' / name,
                    state, (retained,))
PY
assert_content "$WORK/homebrew/plugins/mixed-legacy/main.py" 'main:new'

reset_plugins
write_plugin "$WORK/homebrew/plugins/legacy" legacy 0.1.0 old-install
write_plugin "$WORK/plugins/legacy" legacy 0.2.0 new-bundle
sync_plugins
assert_content "$WORK/homebrew/plugins/legacy/package.json" '{"name":"legacy","version":"0.2.0"}'
assert_content "$WORK/homebrew/plugins/legacy/main.py" 'main:new-bundle'

reset_plugins
write_plugin "$WORK/homebrew/plugins/custom" custom 0.1.0 local-custom
write_plugin "$WORK/plugins/custom" custom 0.1.0 bundle-custom
sync_plugins
assert_content "$WORK/homebrew/plugins/custom/main.py" 'main:local-custom'

reset_plugins
write_plugin "$WORK/plugins/cache" cache 0.1.0 v1
sync_plugins
mkdir -p "$WORK/homebrew/plugins/cache/__pycache__"
printf 'bytecode\n' >"$WORK/homebrew/plugins/cache/__pycache__/main.cpython-311.pyc"
write_plugin "$WORK/plugins/cache" cache 0.1.0 v2
sync_plugins
assert_content "$WORK/homebrew/plugins/cache/main.py" 'main:v2'

reset_plugins
write_plugin "$WORK/plugins/demo" demo 0.1.0
printf '{\n  "branch": 0\n}\n' >"$WORK/homebrew/settings/loader.json"
mkdir -p "$WORK/homebrew/settings/demo"
printf 'plugin setting\n' >"$WORK/homebrew/settings/demo/config.json"
write_plugin "$WORK/homebrew/plugins/keepme" keepme 0.1.0 keep
sync_plugins
assert_content "$WORK/homebrew/settings/loader.json" '{
  "branch": 0
}'
assert_content "$WORK/homebrew/settings/demo/config.json" 'plugin setting'
assert_content "$WORK/homebrew/plugins/keepme/main.py" 'main:keep'

# Architecture-aware same-version migration.
write_elf() {
    local path=$1 machine=$2 marker=$3
    mkdir -p "$(dirname -- "$path")"
    python3 - "$path" "$machine" "$marker" <<'PY'
import struct
import sys

path, machine, marker = sys.argv[1], int(sys.argv[2]), sys.argv[3]
ident = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\x00" * 8
header = ident + struct.pack(
    "<HHIQQQIHHHHHH",
    2,        # e_type: ET_EXEC
    machine,  # e_machine: 183 AArch64, 62 x86-64
    1,        # e_version
    0x400000, 64, 0, 0, 64, 56, 1, 0, 0, 0,
)
phdr = struct.pack("<IIQQQQQQ", 1, 4, 0, 0x400000, 0x400000, 0, 0, 0x1000)
with open(path, "wb") as handle:
    handle.write(header + phdr + marker.encode() + b"\n")
PY
    chmod +x "$path"
}

# Same version, installed x86-64: the bundled native AArch64 must replace it.
reset_plugins
write_elf "$WORK/homebrew/services/PluginLoader" 62 installed-x86
printf 'v3.3.0\n' >"$WORK/homebrew/services/.loader.version"
write_elf "$WORK/bundled/PluginLoader" 183 bundled-arm64
printf 'v3.3.0\n' >"$WORK/bundled/.loader.version"
PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$WORK/homebrew/services/.loader.version" 'v3.3.0'
cmp -s "$WORK/homebrew/services/PluginLoader" "$WORK/bundled/PluginLoader" ||
    fail "same-version installed x86-64 loader was not replaced by bundled AArch64"

# Same version, installed native AArch64: preserve inode and exact bytes.
reset_plugins
write_elf "$WORK/homebrew/services/PluginLoader" 183 installed-arm64
printf 'v3.3.0\n' >"$WORK/homebrew/services/.loader.version"
cp "$WORK/homebrew/services/PluginLoader" "$WORK/preserved-arm64"
before=$(stat -c '%i %y' "$WORK/homebrew/services/PluginLoader")
write_elf "$WORK/bundled/PluginLoader" 183 bundled-arm64
printf 'v3.3.0\n' >"$WORK/bundled/.loader.version"
PATH="$WORK/bin:$PATH" "$WORK/sync"
after=$(stat -c '%i %y' "$WORK/homebrew/services/PluginLoader")
[[ "$before" == "$after" ]] || fail "same-version native AArch64 loader was rewritten"
cmp -s "$WORK/homebrew/services/PluginLoader" "$WORK/preserved-arm64" ||
    fail "same-version native AArch64 loader content changed"
assert_content "$WORK/homebrew/services/.loader.version" 'v3.3.0'

# Newer installed x86-64 must not be downgraded to an older bundled ARM64.
reset_plugins
write_elf "$WORK/homebrew/services/PluginLoader" 62 installed-x86-newer
printf 'v3.4.0\n' >"$WORK/homebrew/services/.loader.version"
cp "$WORK/homebrew/services/PluginLoader" "$WORK/preserved-x86-newer"
before=$(stat -c '%i %y' "$WORK/homebrew/services/PluginLoader")
write_elf "$WORK/bundled/PluginLoader" 183 bundled-arm64-older
printf 'v3.3.0\n' >"$WORK/bundled/.loader.version"
PATH="$WORK/bin:$PATH" "$WORK/sync"
after=$(stat -c '%i %y' "$WORK/homebrew/services/PluginLoader")
assert_content "$WORK/homebrew/services/.loader.version" 'v3.4.0'
[[ "$before" == "$after" ]] || fail "newer installed x86-64 loader was rewritten"
cmp -s "$WORK/homebrew/services/PluginLoader" "$WORK/preserved-x86-newer" ||
    fail "newer installed x86-64 loader was downgraded to bundled ARM64"

# Managed/pending coordination and lock contention.
reset_plugins
mkdir -p "$WORK/update-state"
printf '{"managed":true}\n' >"$WORK/update-state/managed.json"
write_elf "$WORK/homebrew/services/PluginLoader" 183 managed-v3.2.8
printf 'v3.2.8-pre1\n' >"$WORK/homebrew/services/.loader.version"
cp "$WORK/homebrew/services/PluginLoader" "$WORK/preserved-managed"
write_elf "$WORK/bundled/PluginLoader" 183 bundled-v3.5.0
printf 'v3.5.0\n' >"$WORK/bundled/.loader.version"
write_plugin "$WORK/plugins/managed-demo" managed-demo 0.1.0
printf '{"branch":1,"keep":true}\n' > "$settings"
PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$WORK/homebrew/services/.loader.version" 'v3.2.8-pre1'
assert_branch 0
cmp -s "$WORK/homebrew/services/PluginLoader" "$WORK/preserved-managed" ||
    fail "managed loader was overwritten by newer bundled loader"
assert_exists "$WORK/homebrew/plugins/managed-demo/main.py"
assert_exists "$WORK/update-state/managed.json"

rm -f "$WORK/homebrew/services/PluginLoader" "$WORK/homebrew/services/.loader.version"
PATH="$WORK/bin:$PATH" "$WORK/sync"
[[ ! -e "$WORK/homebrew/services/PluginLoader" && ! -e "$WORK/homebrew/services/.loader.version" ]] ||
    fail "missing managed loader was re-seeded instead of leaving repair to external updater"
rm -f "$WORK/update-state/managed.json"

ln -s "$WORK/update-state/nonexistent-pending" "$WORK/update-state/pending.json"
printf '{"branch":1,"keep":true}\n' > "$settings"
PATH="$WORK/bin:$PATH" "$WORK/sync"
[[ ! -e "$WORK/homebrew/services/PluginLoader" ]] ||
    fail "pending transaction symlink did not prevent loader seeding"
assert_content "$settings" '{"branch":1,"keep":true}'
rm -f "$WORK/update-state/pending.json"

reset_plugins
printf 'sentinel\n' >"$WORK/homebrew/services/PluginLoader"
printf 'v3.1.0\n' >"$WORK/homebrew/services/.loader.version"
printf 'bundled v3.9.0\n' >"$WORK/bundled/PluginLoader"
chmod +x "$WORK/bundled/PluginLoader"
printf 'v3.9.0\n' >"$WORK/bundled/.loader.version"
write_plugin "$WORK/plugins/locked-demo" locked-demo 0.1.0
set +e
(
    exec 9>"$WORK/armada-update.lock"
    flock -n 9 || exit 1
    PATH="$WORK/bin:$PATH" "$WORK/sync" 2>"$WORK/lock.err"
)
rc=$?
set -e
[[ "$rc" -eq 75 ]] || fail "expected exit 75 when update lock busy, got $rc"
assert_content "$WORK/homebrew/services/PluginLoader" 'sentinel'
assert_content "$WORK/homebrew/services/.loader.version" 'v3.1.0'
[[ ! -e "$WORK/homebrew/plugins/locked-demo" ]] || fail "plugins seeded while update lock was held"

# A later retry must complete both loader and plugin seeding after lock release.
PATH="$WORK/bin:$PATH" "$WORK/sync"
assert_content "$WORK/homebrew/services/.loader.version" 'v3.9.0'
assert_exists "$WORK/homebrew/plugins/locked-demo/main.py"
grep -q '^Restart=on-failure$' "$ROOT/system_files/usr/lib/systemd/system/armada-decky-sync.service"
printf 'decky sync tests passed\n'

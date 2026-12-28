#!/usr/bin/env bash
# Isolated regression tests for build_files/45-install-decky-plugins.sh.
# curl and systemctl are stubbed; a rewritten copy of the production script
# points its hard-coded image paths at a per-case sandbox.
#
# Both channel pins and a compatible Loader for each UI are bundled. Prefetched metadata is preferred over fetching
# the same tags directly. Wrong-channel metadata and unsafe payloads are rejected.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/build_files/45-install-decky-plugins.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

LIST_URL='https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases?per_page=100'
TAG_URL='https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/tags/v3.3.1-pre1'
LATEST_URL='https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/latest'
TARGET_TAG='v3.3.1-pre1'
STABLE_TAG='v3.3.1'
STABLE_URL='https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/tags/v3.3.1'

FAKE="$WORK/fake"
FIXTURES="$WORK/fixtures"
BIN="$WORK/bin"
CURL_LOG="$WORK/curl.log"
SYSTEMCTL_LOG="$WORK/systemctl.log"
mkdir -p "$BIN" "$FIXTURES"

# Rewrite only the hard-coded production destinations/source roots. The
# install_plugin calls and release logic themselves stay untouched.
sed \
    -e "s|/ctx/decky/|$FAKE/ctx/decky/|g" \
    -e "s|/packages/decky-dist|$FAKE/packages/decky-dist|g" \
    -e "s|/packages/decky-store-dist|$FAKE/packages/decky-store-dist|g" \
    -e "s|/packages/decky-emulation-dist|$FAKE/packages/decky-emulation-dist|g" \
    -e "s|/packages/decky-mobile-dist|$FAKE/packages/decky-mobile-dist|g" \
    -e "s|/usr/share/decky-plugins|$FAKE/usr/share/decky-plugins|g" \
    -e "s|/usr/share/decky-loader|$FAKE/usr/share/decky-loader|g" \
    -e "s|/usr/lib/armada|$FAKE/usr/lib/armada|g" \
    -e "s|/usr/lib/decky-loader/armada-decky-sync|$FAKE/usr/lib/decky-loader/armada-decky-sync|g" \
    -e "s|/etc/systemd/system/plugin_loader.service|$FAKE/etc/systemd/system/plugin_loader.service|g" \
    -e "s|/run/secrets/decky_releases|$FAKE/run/secrets/decky_releases|g" \
    -e "s|/ctx/build_files/|$FAKE/ctx/build_files/|g" \
    "$SRC" >"$WORK/build-under-test.sh"
chmod +x "$WORK/build-under-test.sh"

cat >"$BIN/curl" <<'EOF'
#!/usr/bin/env bash
set -u
out=""
url=""
while (($#)); do
    case "$1" in
        -o|--output) out=$2; shift 2 ;;
        --retry|--retry-delay|--connect-timeout|--max-time|-m|-w|--write-out|-H|--header|-A|--user-agent|--proto|--proto-redir) shift 2 ;;
        -*) shift ;;
        *) url=$1; shift ;;
    esac
done
[[ -n "$url" ]] || { echo "curl stub: no URL" >&2; exit 2; }
printf '%s\n' "$url" >>"$CURL_LOG"

emit() {
    if [[ -n "$out" ]]; then cp -- "$1" "$out"; else cat -- "$1"; fi
}

case "$url" in
    https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/tags/v4.0.0-pre2)
        emit "$FIXTURE_DIR/vite.json"
        exit 0
        ;;
    https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/tags/v3.3.1)
        emit "$FIXTURE_DIR/stable.json"
        exit 0
        ;;
    "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/tags/$(<"$FIXTURE_DIR/tag.txt")")
        if [[ -f "$FIXTURE_DIR/release.json" ]]; then
            emit "$FIXTURE_DIR/release.json"
            exit 0
        fi
        echo "curl stub: release tag not found" >&2
        exit 22
        ;;
    "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/latest")
        echo "curl stub: refusing releases/latest; preview policy requires the exact pinned tag" >&2
        exit 22
        ;;
    https://api.github.com/repos/SteamDeckHomebrew/decky-loader/*)
        echo "curl stub: refusing non-contract release URL $url" >&2
        exit 22
        ;;
esac

rest=""
case "$url" in
    https://raw.githubusercontent.com/SteamDeckHomebrew/decky-loader/*)
        rest=${url#https://raw.githubusercontent.com/SteamDeckHomebrew/decky-loader/}
        ;;
    https://github.com/SteamDeckHomebrew/decky-loader/raw/*)
        rest=${url#https://github.com/SteamDeckHomebrew/decky-loader/raw/}
        ;;
esac
if [[ -n "$rest" ]]; then
    [[ "$rest" == refs/tags/* ]] && rest=${rest#refs/tags/}
    tag=${rest%%/*}
    path=${rest#*/}
    if [[ "$tag" == "v3.3.1" && "$path" == "dist/plugin_loader-release.service" ]]; then
        emit "$FIXTURE_DIR/service-release.txt"
        exit 0
    fi
    echo "curl stub: refusing service URL $url" >&2
    exit 22
fi

case "$url" in
    */v4.0.0-pre2/PluginLoader-arm64) emit "$FIXTURE_DIR/vite.bin"; exit 0 ;;
    */v3.3.1/PluginLoader-arm64) emit "$FIXTURE_DIR/stable.bin"; exit 0 ;;
esac
case "${url##*/}" in
    PluginLoader-arm64) emit "$FIXTURE_DIR/arm64.bin"; exit 0 ;;
    PluginLoader) emit "$FIXTURE_DIR/x86.bin"; exit 0 ;;
esac
echo "curl stub: refusing URL $url" >&2
exit 22
EOF
chmod +x "$BIN/curl"

cat >"$BIN/systemctl" <<'EOF'
#!/usr/bin/env bash
set -u
printf '%s\n' "$*" >>"${SYSTEMCTL_LOG:?}"
EOF
chmod +x "$BIN/systemctl"

make_fixtures() {
    local dir=$1 mode=$2
    rm -rf "$dir"
    mkdir -p "$dir"
    python3 - "$dir" "$mode" <<'PY'
import hashlib
import json
import os
import struct
import sys

out, mode = sys.argv[1], sys.argv[2]
tag = "v3.3.1-pre1"
base = "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/" + tag


def elf(machine, marker):
    ident = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\x00" * 8
    header = ident + struct.pack(
        "<HHIQQQIHHHHHH",
        2,        # e_type: ET_EXEC
        machine,  # e_machine: 183 AArch64, 62 x86-64
        1,        # e_version
        0x400000, 64, 0, 0, 64, 56, 1, 0, 0, 0,
    )
    phdr = struct.pack("<IIQQQQQQ", 1, 4, 0, 0x400000, 0x400000, 0, 0, 0x1000)
    return header + phdr + marker + b"\n"


def sha256(body):
    return hashlib.sha256(body).hexdigest()


def asset(name, body, asset_id, body_digest=None, url=None):
    return {
        "id": asset_id,
        "name": name,
        "size": len(body),
        "digest": "sha256:" + (body_digest or sha256(body)),
        "browser_download_url": url or (base + "/" + name),
    }


arm = elf(183, b"arm64-fixture")
x86 = elf(62, b"x86-fixture")
served_arm = x86 if mode == "wrong-arch" else arm
ARM_ID = 9002

if mode in ("success", "stable-only", "wrong-stable-track"):
    assets = [asset("PluginLoader", x86, 9001), asset("PluginLoader-arm64", served_arm, ARM_ID)]
elif mode == "missing-arm64":
    assets = [asset("PluginLoader", x86, 9001)]
elif mode == "digest-mismatch":
    assets = [
        asset("PluginLoader", x86, 9001),
        asset("PluginLoader-arm64", served_arm, ARM_ID, sha256(b"not the served bytes")),
    ]
elif mode == "size-mismatch":
    arm_asset = asset("PluginLoader-arm64", served_arm, ARM_ID)
    arm_asset["size"] = len(served_arm) + 1
    assets = [asset("PluginLoader", x86, 9001), arm_asset]
elif mode == "missing-digest":
    arm_asset = asset("PluginLoader-arm64", served_arm, ARM_ID)
    del arm_asset["digest"]
    assets = [asset("PluginLoader", x86, 9001), arm_asset]
elif mode == "bad-origin":
    assets = [
        asset("PluginLoader", x86, 9001),
        asset("PluginLoader-arm64", served_arm, ARM_ID, url="https://evil.example/PluginLoader-arm64"),
    ]
elif mode == "wrong-arch":
    assets = [asset("PluginLoader", x86, 9001), asset("PluginLoader-arm64", served_arm, ARM_ID)]
elif mode == "no-eligible":
    assets = [asset("PluginLoader", x86, 9001), asset("PluginLoader-arm64", served_arm, ARM_ID)]
else:
    raise SystemExit("unknown fixture mode: " + mode)

# The older prerelease carries its own valid ARM64 asset with distinct IDs, so
# a missing-arm64 refusal on the target proves there is no old-release fallback.
older_base = "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/v3.2.10-pre1"
older_assets = [
    asset("PluginLoader", x86, 8001, url=older_base + "/PluginLoader"),
    asset("PluginLoader-arm64", arm, 8002, url=older_base + "/PluginLoader-arm64"),
]

# The older prerelease v3.3.0-pre1 carries its own coherent valid ARM64 asset
# with distinct IDs, so a corrupted target stable release cannot fall back to it.
pre_base = "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/v3.3.0-pre1"
pre_assets = [
    asset("PluginLoader", x86, 8101, url=pre_base + "/PluginLoader"),
    asset("PluginLoader-arm64", arm, 8102, url=pre_base + "/PluginLoader-arm64"),
]


def release(rel_id, tag_name, published_at, prerelease, draft, rel_assets=None):
    # Non-target entries reuse the target assets unless overridden: selecting
    # the wrong release is detected by the version and service expectations,
    # not by asset URLs.
    return {
        "id": rel_id,
        "tag_name": tag_name,
        "published_at": published_at,
        "draft": draft,
        "prerelease": prerelease,
        "assets": rel_assets if rel_assets is not None else assets,
    }


if mode == "no-eligible":
    # Only a draft v* release and a published non-v tag: no eligible release.
    releases = [
        release(104, "v3.4.0-pre1", "2026-10-21T09:30:00Z", True, True),
        release(105, "nightly-build", "2026-10-22T00:00:00Z", False, False),
    ]
elif mode == "stable-only":
    # Only the same-base stable release is present; it must be refused because
    # the pinned preview tag is a prerelease.
    releases = [

    ]
else:
    releases = [
        # Older prerelease with its own valid ARM64 asset: latest-by-published_at
        # must win over array order, and refusal cases must not fall back here.
        release(102, "v3.2.10-pre1", "2026-09-02T03:04:05Z", True, False, older_assets),
        # Older prerelease v3.3.0-pre1 with its own coherent assets: must not be
        # selected over the newer pinned prerelease and must not be reused as
        # fallback assets for the target release.
        release(103, "v3.3.0-pre1", "2026-10-18T01:21:08Z", True, False, pre_assets),
        # Target: pinned non-draft prerelease v3.3.1-pre1.
        release(101, "v3.3.1-pre1", "2026-10-20T12:00:00Z", True, False),

        # Still newer draft prerelease: drafts must be filtered out.
        release(104, "v3.4.0-pre1", "2026-10-21T09:30:00Z", True, True),
    ]

stable = elf(183, b"stable-arm64-fixture")
stable_release = release(
    106, "v3.3.1", "2026-10-22T12:00:00Z", mode == "wrong-stable-track", False,
    [asset("PluginLoader-arm64", stable, 9003, url=
           "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/v3.3.1/PluginLoader-arm64")],
)
releases.append(stable_release)
vite = elf(183, b"vite-arm64-fixture")
vite_release = release(
    107, "v4.0.0-pre2", "2026-12-01T12:00:00Z", True, False,
    [asset("PluginLoader-arm64", vite, 9004, url=
           "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/v4.0.0-pre2/PluginLoader-arm64")],
)
releases.append(vite_release)
with open(os.path.join(out, "vite.json"), "w") as handle:
    json.dump(vite_release, handle)
with open(os.path.join(out, "vite.bin"), "wb") as handle:
    handle.write(vite)
with open(os.path.join(out, "stable.json"), "w") as handle:
    json.dump(stable_release, handle, indent=2)
with open(os.path.join(out, "stable.bin"), "wb") as handle:
    handle.write(stable)
with open(os.path.join(out, "releases.json"), "w") as handle:
    json.dump(releases, handle, indent=2)

target = next((item for item in releases if item.get("tag_name") == tag), None)
if target is not None:
    with open(os.path.join(out, "release.json"), "w") as handle:
        json.dump(target, handle, indent=2)
with open(os.path.join(out, "arm64.bin"), "wb") as handle:
    handle.write(served_arm)
with open(os.path.join(out, "x86.bin"), "wb") as handle:
    handle.write(x86)
with open(os.path.join(out, "tag.txt"), "w") as handle:
    handle.write(tag + "\n")
with open(os.path.join(out, "service-release.txt"), "w") as handle:
    handle.write(
        "[Unit]\n"
        "Description=Decky Loader service fixture v3.3.1\n"
        "X-Armada-Fixture=service-release.txt@v3.3.1\n"
        "After=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        "ExecStart=${HOMEBREW_FOLDER}/services/PluginLoader\n"
        "Restart=always\n"
        "\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )
PY
}

CASE=""
CASE_FAILED=0
FAILED=0

case_fail() { printf '  FAIL: %s\n' "$*" >&2; CASE_FAILED=1; }

assert_exists() { [[ -e "$1" ]] || case_fail "missing $1"; }
assert_absent() { [[ ! -e "$1" ]] || case_fail "unexpected $1"; }

# Every case must prove the preview-channel policy was exercised: the exact
# pinned tag was requested from the by-tag endpoint and releases/latest never was.
assert_preview_release_list() {
    grep -qxF "$TAG_URL" "$CURL_LOG" ||
        case_fail "did not request the pinned release by tag"
    if grep -qF "$LATEST_URL" "$CURL_LOG"; then
        case_fail "requested releases/latest instead of the pinned release tag"
    fi
    if grep -qxF "$LIST_URL" "$CURL_LOG"; then
        case_fail "requested the release list instead of the pinned release tag"
    fi
}

assert_no_release_api() {
    if grep -qF 'https://api.github.com/repos/SteamDeckHomebrew/decky-loader/' "$CURL_LOG"; then
        case_fail "used the release API despite a prefetched release list"
    fi
}

install_prefetched_releases() {
    local source=$1
    mkdir -p "$FAKE/run/secrets"
    case "$source" in
        prefetch) cp -- "$FIXTURES/$CASE/releases.json" "$FAKE/run/secrets/decky_releases" ;;
        prefetch-empty) : >"$FAKE/run/secrets/decky_releases" ;;
        prefetch-malformed) printf 'not a release list' >"$FAKE/run/secrets/decky_releases" ;;
        *) case_fail "unknown prefetch source $source" ;;
    esac
}

setup_case() {
    CASE=$1
    CASE_FAILED=0
    rm -rf "$FAKE"
    mkdir -p "$FAKE/ctx/decky" "$FAKE/packages" \
        "$FAKE/usr/share/decky-loader" "$FAKE/usr/lib/decky-loader" \
        "$FAKE/etc/systemd/system" "$FAKE/usr/lib/armada"
    mkdir -p "$FAKE/ctx/build_files"
    cp "$ROOT/build_files/decky-bundle-pins.sh" "$FAKE/ctx/build_files/"
    printf '%s\n' "$TARGET_TAG" >"$FAKE/ctx/build_files/decky-preview-version"
    printf '%s\r\n' "$STABLE_TAG" >"$FAKE/ctx/build_files/decky-stable-version"
    # Real updates module from the system tree, not a stub: the installer must
    # exercise the actual updates.decky_release selector under PYTHONPATH.
    cp -a "$ROOT/system_files/usr/lib/armada/updates" "$FAKE/usr/lib/armada/updates"

    local plugin dist
    for plugin in armada-control armada-store armada-emulation armada-mobile; do
        mkdir -p "$FAKE/ctx/decky/$plugin/py_modules"
        printf '{"name":"%s"}\n' "$plugin" >"$FAKE/ctx/decky/$plugin/plugin.json"
        printf '{"name":"%s","version":"1.0.0"}\n' "$plugin" >"$FAKE/ctx/decky/$plugin/package.json"
        printf 'main:%s\n' "$plugin" >"$FAKE/ctx/decky/$plugin/main.py"
        printf 'module:%s\n' "$plugin" >"$FAKE/ctx/decky/$plugin/py_modules/__init__.py"
    done

    # Synced upstream source: the Freedom Control dependency now provides the
    # armada-control plugin at ctx/decky/freedom-control/decky/armada-control.
    # Its markers are unique. The legacy ctx/decky/armada-control fixture above
    # is kept unchanged so an installer that still copies it keeps running and
    # fails only the freedom-control comparisons in success_case.
    local fc="$FAKE/ctx/decky/freedom-control/decky/armada-control"
    mkdir -p "$fc/py_modules"
    printf '{"name":"Freedom Control"}\n' >"$fc/plugin.json"
    printf '{"name":"freedom-control","version":"1.0.0"}\n' >"$fc/package.json"
    printf 'main:freedom-control\n' >"$fc/main.py"
    printf 'module:freedom-control\n' >"$fc/py_modules/__init__.py"

    local shared="$FAKE/ctx/decky/shared/armada-apps/py_modules/armada_apps"
    mkdir -p "$shared" "$FAKE/ctx/decky/armada-store/icons" "$FAKE/ctx/decky/armada-emulation/templates"
    printf 'shared\n' >"$shared/__init__.py"
    printf '{}\n' >"$FAKE/ctx/decky/armada-store/catalog-v1.json"
    printf '<svg/>\n' >"$FAKE/ctx/decky/armada-store/icons/cpu.svg"
    printf '{}\n' >"$FAKE/ctx/decky/armada-emulation/catalog.json"
    printf 'template\n' >"$FAKE/ctx/decky/armada-emulation/templates/example"

    for dist in decky-dist decky-store-dist decky-emulation-dist decky-mobile-dist; do
        mkdir -p "$FAKE/packages/$dist"
        printf 'js:%s\n' "$dist" >"$FAKE/packages/$dist/index.js"
        printf 'map:%s\n' "$dist" >"$FAKE/packages/$dist/index.js.map"
    done
    printf '#!/bin/sh\nexit 0\n' >"$FAKE/usr/lib/decky-loader/armada-decky-sync"
    chmod 0755 "$FAKE/usr/lib/decky-loader/armada-decky-sync"

    : >"$CURL_LOG"
    : >"$SYSTEMCTL_LOG"
}

run_bundle() {
    PATH="$BIN:$PATH" \
    FIXTURE_DIR="$FIXTURES/$CASE" \
    CURL_LOG="$CURL_LOG" \
    SYSTEMCTL_LOG="$SYSTEMCTL_LOG" \
        "$WORK/build-under-test.sh" >"$WORK/$CASE.log" 2>&1
}

success_case() {
    local name=${1:-success} source=${2:-api} mode=${3:-success}
    setup_case "$name"
    make_fixtures "$FIXTURES/$name" "$mode"
    if [[ "$source" != api ]]; then
        install_prefetched_releases "$source"
    fi

    local rc=0
    run_bundle || rc=$?
    if [[ $rc -ne 0 ]]; then
        case_fail "script exited $rc"
        tail -n 20 "$WORK/$CASE.log" >&2 || true
        return
    fi

    if [[ "$source" == api ]]; then
        assert_preview_release_list
    else
        assert_no_release_api
    fi

    if [[ "$source" == api ]]; then
        grep -qxF "$STABLE_URL" "$CURL_LOG" ||
            case_fail "did not request the exact stable release"
    fi
    local stable_root="$FAKE/usr/share/decky-loader"
    cmp -s "$FIXTURES/$name/stable.bin" "$stable_root/PluginLoader" ||
        case_fail "root bundled loader is not the pinned ARM64 stable asset"
    [[ -f "$stable_root/.loader.version" && "$(<"$stable_root/.loader.version")" == "$STABLE_TAG" ]] ||
        case_fail "missing or incorrect stable version"
    [[ -f "$stable_root/release.json" ]] &&
        jq -e --arg tag "$STABLE_TAG" '.tag == $tag and .asset_id == 9003' \
            "$stable_root/release.json" >/dev/null ||
        case_fail "missing or incorrect stable release metadata"

    cmp -s "$FIXTURES/$name/vite.bin" "$stable_root/compat-vite/PluginLoader" ||
        case_fail "missing compatible Vite loader"
    assert_exists "$stable_root/compat-vite/release.json"
    grep -qxF 'enable armada-decky-ui.path' "$SYSTEMCTL_LOG" ||
        case_fail "Steam UI watcher not enabled"
    grep -qxF 'enable armada-decky-ui-pending.path' "$SYSTEMCTL_LOG" ||
        case_fail "Steam UI recheck queue not enabled"
    grep -qxF 'enable armada-decky-ui.service' "$SYSTEMCTL_LOG" ||
        case_fail "managed loader not checked at boot"
    local loader="$stable_root/preview/PluginLoader"
    local version_file="$stable_root/preview/.loader.version"
    assert_exists "$loader"
    if [[ -f "$loader" ]] && ! cmp -s "$FIXTURES/$name/arm64.bin" "$loader"; then
        case_fail "installed loader is not the PluginLoader-arm64 asset"
    fi

    if [[ -f "$version_file" ]]; then
        [[ "$(<"$version_file")" == "$TARGET_TAG" ]] || case_fail "wrong recorded loader version"
    else
        case_fail "missing .loader.version"
    fi

    local release_json="$stable_root/preview/release.json"
    if [[ -f "$release_json" ]]; then
        python3 - "$release_json" "$FIXTURES/$name/arm64.bin" <<'PY' || case_fail "release.json does not match the installed release"
import hashlib
import json
import sys

meta_path, blob_path = sys.argv[1], sys.argv[2]
with open(meta_path) as handle:
    meta = json.load(handle)
with open(blob_path, "rb") as handle:
    blob = handle.read()
expected = {
    "release_id": 101,
    "tag": "v3.3.1-pre1",
    "published_at": "2026-10-20T12:00:00Z",
    "asset_id": 9002,
    "url": "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/v3.3.1-pre1/PluginLoader-arm64",
    "size": len(blob),
    "sha256": hashlib.sha256(blob).hexdigest(),
}
for key, value in expected.items():
    if meta.get(key) != value:
        raise SystemExit("release.json %s: %r != %r" % (key, meta.get(key), value))
PY
    else
        case_fail "missing release.json"
    fi

    local service="$FAKE/etc/systemd/system/plugin_loader.service"
    if [[ -f "$service" ]]; then
        grep -qF '/var/home/armada/homebrew/services/PluginLoader' "$service" ||
            case_fail "HOMEBREW_FOLDER was not substituted"
        if grep -qF '${HOMEBREW_FOLDER}' "$service"; then
            case_fail "service still contains \${HOMEBREW_FOLDER}"
        fi
        grep -qF "Decky Loader service fixture $STABLE_TAG" "$service" ||
            case_fail "service did not come from the $STABLE_TAG tag"
        grep -qF "X-Armada-Fixture=service-release.txt@$STABLE_TAG" "$service" ||
            case_fail "service did not come from the stable fixture"
        if [[ -f "$service" ]] && ! cmp -s "$service" "$WORK/service.expected"; then
            case_fail "installed service differs from the exact-tag stable fixture"
        fi
    else
        case_fail "missing plugin_loader.service"
    fi

    grep -qxF 'enable armada-decky-sync.service' "$SYSTEMCTL_LOG" ||
        case_fail "armada-decky-sync.service not enabled"
    grep -qxF 'enable plugin_loader.service' "$SYSTEMCTL_LOG" ||
        case_fail "plugin_loader.service not enabled"

    local plugin rel
    for plugin in armada-control armada-store armada-emulation armada-mobile; do
        for rel in plugin.json package.json main.py py_modules/__init__.py dist/index.js; do
            assert_exists "$FAKE/usr/share/decky-plugins/$plugin/$rel"
        done
        assert_absent "$FAKE/usr/share/decky-plugins/$plugin/dist/index.js.map"
    done

    for plugin in armada-store armada-emulation armada-mobile; do
        assert_exists "$FAKE/usr/share/decky-plugins/$plugin/py_modules/armada_apps/__init__.py"
    done
    assert_absent "$FAKE/usr/share/decky-plugins/armada-control/py_modules/armada_apps"
    assert_exists "$FAKE/usr/share/decky-plugins/armada-store/catalog-v1.json"
    assert_exists "$FAKE/usr/share/decky-plugins/armada-store/icons/cpu.svg"
    assert_exists "$FAKE/usr/share/decky-plugins/armada-emulation/catalog.json"
    assert_exists "$FAKE/usr/share/decky-plugins/armada-emulation/templates/example"

    # The installed armada-control must be bundled from the Freedom Control
    # dependency source, not the legacy ctx/decky/armada-control tree.
    local fc_src="$FAKE/ctx/decky/freedom-control/decky/armada-control"
    local installed="$FAKE/usr/share/decky-plugins/armada-control"
    local fc_rel
    for fc_rel in plugin.json package.json main.py py_modules/__init__.py; do
        if [[ ! -f "$installed/$fc_rel" ]]; then
            case_fail "missing installed armada-control/$fc_rel"
        elif ! cmp -s "$fc_src/$fc_rel" "$installed/$fc_rel"; then
            case_fail "installed armada-control/$fc_rel is not from the freedom-control source"
        fi
    done
    if [[ -f "$installed/plugin.json" ]] &&
        ! grep -qE '"name"[[:space:]]*:[[:space:]]*"Freedom Control"' "$installed/plugin.json"; then
        case_fail "installed armada-control plugin.json does not name Freedom Control"
    fi
    # Keep the installed directory name armada-control for runtime/settings
    # compatibility: no parallel freedom-control destination may appear.
    assert_absent "$FAKE/usr/share/decky-plugins/freedom-control"

    local downloads
    downloads=$(grep -c '/releases/download/' "$CURL_LOG" || true)
    [[ "$downloads" -eq 3 ]] || case_fail "expected three pinned release asset downloads, got $downloads"
    grep -qxF "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/$STABLE_TAG/PluginLoader-arm64" "$CURL_LOG" ||
        case_fail "did not download PluginLoader-arm64 from $STABLE_TAG"
    grep -qxF "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/$TARGET_TAG/PluginLoader-arm64" "$CURL_LOG" ||
        case_fail "did not download PluginLoader-arm64 from $TARGET_TAG"
    if grep -qE '/PluginLoader$' "$CURL_LOG"; then
        case_fail "downloaded the x86 PluginLoader asset"
    fi

    grep -qxF "https://raw.githubusercontent.com/SteamDeckHomebrew/decky-loader/$STABLE_TAG/dist/plugin_loader-release.service" "$CURL_LOG" ||
        case_fail "service not fetched from the $STABLE_TAG release service"
    if grep -qF 'plugin_loader-prerelease.service' "$CURL_LOG"; then
        case_fail "fetched an unused prerelease service"
    fi
    if grep -qE 'decky-loader/(main|refs/heads/main)/' "$CURL_LOG"; then
        case_fail "fetched the service from main"
    fi
}

refusal_case() {
    local name=$1 mode=${2:-$1} source=${3:-api}
    setup_case "$name"
    make_fixtures "$FIXTURES/$name" "$mode"
    if [[ "$source" != api ]]; then
        install_prefetched_releases "$source"
    fi

    local rc=0
    run_bundle || rc=$?
    if [[ $rc -eq 0 ]]; then
        case_fail "script accepted a release it should refuse"
        tail -n 20 "$WORK/$CASE.log" >&2 || true
    fi

    if [[ "$source" == api ]]; then
        assert_preview_release_list
    else
        assert_no_release_api
        case "$source" in
            prefetch-empty | prefetch-malformed)
                if grep -qE '/releases/download/|/PluginLoader(-arm64)?$|plugin_loader-(release|prerelease)[.]service' "$CURL_LOG"; then
                    case_fail "attempted downloads after an invalid prefetched release list"
                fi
                if grep -qxF "$TAG_URL" "$CURL_LOG"; then
                    case_fail "used the release API despite an invalid prefetched release list"
                fi
                ;;
        esac
    fi
    assert_absent "$FAKE/usr/share/decky-loader/.loader.version"
    assert_absent "$FAKE/usr/share/decky-loader/release.json"
    assert_absent "$FAKE/usr/share/decky-loader/PluginLoader"
    assert_absent "$FAKE/usr/share/decky-loader/preview/PluginLoader"
    if [[ -s "$SYSTEMCTL_LOG" ]]; then
        case_fail "enabled services after refusing the release"
    fi

    case "$mode" in
        missing-arm64)
            if grep -qE '/PluginLoader$' "$CURL_LOG"; then
                case_fail "fell back to the x86 PluginLoader asset"
            fi
            if [[ -f "$FAKE/usr/share/decky-loader/PluginLoader" ]] &&
                cmp -s "$FAKE/usr/share/decky-loader/PluginLoader" "$FIXTURES/$name/x86.bin"; then
                case_fail "installed the x86 loader"
            fi
            ;;
        digest-mismatch)
            grep -qxF "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/$TARGET_TAG/PluginLoader-arm64" "$CURL_LOG" ||
                case_fail "did not attempt the ARM64 asset"
            ;;
        wrong-arch)
            grep -qxF "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/$TARGET_TAG/PluginLoader-arm64" "$CURL_LOG" ||
                case_fail "did not attempt the ARM64 asset"
            if [[ -f "$FAKE/usr/share/decky-loader/PluginLoader" ]] &&
                cmp -s "$FAKE/usr/share/decky-loader/PluginLoader" "$FIXTURES/$name/x86.bin"; then
                case_fail "installed a non-AArch64 ELF"
            fi
            ;;
        size-mismatch)
            grep -qxF "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/$TARGET_TAG/PluginLoader-arm64" "$CURL_LOG" ||
                case_fail "did not attempt the ARM64 asset"
            ;;
        bad-origin)
            if grep -qF 'https://evil.example/PluginLoader-arm64' "$CURL_LOG"; then
                case_fail "attempted to download an asset from a non-official origin"
            fi
            if grep -qE '/releases/download/' "$CURL_LOG"; then
                case_fail "downloaded an asset despite a non-official asset origin"
            fi
            ;;
        missing-digest)
            if grep -qE '/releases/download/' "$CURL_LOG"; then
                case_fail "downloaded an asset whose metadata lacks a digest"
            fi
            ;;
        no-eligible|wrong-stable-track)
            local downloads
            downloads=$(grep -c '/releases/download/' "$CURL_LOG" || true)
            [[ "$downloads" -eq 0 ]] ||
                case_fail "attempted $downloads asset download(s) without an eligible release"
            if grep -qE '/PluginLoader(-arm64)?$' "$CURL_LOG"; then
                case_fail "attempted a PluginLoader download without an eligible release"
            fi
            if grep -qE 'plugin_loader-(release|prerelease)\.service' "$CURL_LOG"; then
                case_fail "attempted a service fetch without an eligible release"
            fi
            assert_absent "$FAKE/usr/share/decky-loader/PluginLoader"
            assert_absent "$FAKE/etc/systemd/system/plugin_loader.service"
            ;;
    esac
}

run_case() {
    local name=$1 fn=$2
    shift 2
    printf '\n== %s ==\n' "$name"
    CASE=$name
    CASE_FAILED=0
    "$fn" "$@"
    if [[ $CASE_FAILED -eq 0 ]]; then
        printf 'PASS %s\n' "$name"
    else
        printf 'FAIL %s\n' "$name" >&2
        FAILED=$((FAILED + 1))
    fi
}

# Expected service content is identical for every case; build it once.
make_fixtures "$FIXTURES/_expected" success
sed 's#${HOMEBREW_FOLDER}#/var/home/armada/homebrew#g' \
    "$FIXTURES/_expected/service-release.txt" >"$WORK/service.expected"

run_case success success_case
run_case prefetched-success success_case prefetched-success prefetch
run_case wrong-stable-track refusal_case wrong-stable-track wrong-stable-track prefetch
run_case stable-only refusal_case stable-only stable-only api
run_case prefetched-stable-only refusal_case prefetched-stable-only stable-only prefetch
run_case missing-arm64 refusal_case missing-arm64
run_case digest-mismatch refusal_case digest-mismatch
run_case wrong-arch refusal_case wrong-arch
run_case size-mismatch refusal_case size-mismatch
run_case bad-origin refusal_case bad-origin
run_case missing-digest refusal_case missing-digest
run_case no-eligible refusal_case no-eligible
run_case prefetched-empty refusal_case prefetched-empty success prefetch-empty
run_case prefetched-malformed refusal_case prefetched-malformed success prefetch-malformed
run_case prefetched-digest-mismatch refusal_case prefetched-digest-mismatch digest-mismatch prefetch
run_case prefetched-wrong-arch refusal_case prefetched-wrong-arch wrong-arch prefetch

if [[ $FAILED -ne 0 ]]; then
    printf '\n%d case(s) failed\n' "$FAILED" >&2
    exit 1
fi
printf '\ndecky bundle tests passed\n'

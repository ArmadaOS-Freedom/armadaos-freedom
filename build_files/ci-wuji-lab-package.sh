#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 2 ]]; then
    printf 'Usage: %s prepare|package <CI image version>\n' "$0" >&2
    exit 2
fi
: "$RUNNER_TEMP" "$GITHUB_WORKSPACE"
[[ "$GITHUB_HEAD_REF" == feat/tb324zc-kshimc ]]
public_dir="$RUNNER_TEMP/wuji-disk-signing"
remove_test_key() {
    if [[ "${WUJI_LAB_PRIVATE_DIR:-}" =~ ^/tmp/armada-wuji-ci[.][[:alnum:]]+$ ]]; then
        rm -f -- "$WUJI_LAB_PRIVATE_DIR/boot.key" "$WUJI_LAB_PRIVATE_DIR/password"
        rmdir -- "$WUJI_LAB_PRIVATE_DIR" 2>/dev/null || true
    fi
}
case "$1" in
    prepare)
        WUJI_LAB_PRIVATE_DIR=$(mktemp -d /tmp/armada-wuji-ci.XXXXXXXX)
        key_dir=$WUJI_LAB_PRIVATE_DIR
        trap remove_test_key ERR
        mkdir "$public_dir"
        export COSIGN_PASSWORD
        COSIGN_PASSWORD=$(openssl rand -hex 32)
        printf '%s' "$COSIGN_PASSWORD" > "$key_dir/password"
        cosign generate-key-pair --output-key-prefix "$key_dir/boot"
        cp -- "$key_dir/boot.pub" "$public_dir/boot.pub"
        rm -- "$key_dir/boot.pub"
        printf 'WUJI_LAB_PRIVATE_DIR=%s\n' "$WUJI_LAB_PRIVATE_DIR" >> "$GITHUB_ENV"
        ;;
    package)
        version=$2
        [[ "$version" =~ ^[0-9]{8}\.[0-9a-f]{7,40}$ ]]
        cd "$GITHUB_WORKSPACE"
        oci="$RUNNER_TEMP/chunked"
        digest=$(skopeo inspect --override-arch arm64 --format '{{.Digest}}' "oci:$oci")
        commit=$(git rev-parse HEAD)
        tagging="$RUNNER_TEMP/wuji-lab-oci"
        mkdir "$tagging"
        cp -al -- "$oci/blobs" "$tagging/blobs"
        cp -- "$oci/oci-layout" "$tagging/oci-layout"
        python3 -B - "$oci" "$tagging" "$digest" <<'PY'
import json, pathlib, sys
original, output = map(pathlib.Path, sys.argv[1:3])
index = json.loads((original/"index.json").read_text())
descriptor, = [d for d in index["manifests"] if d["digest"] == sys.argv[3]]
descriptor.setdefault("annotations", {})["org.opencontainers.image.ref.name"] = "latest"
index["manifests"] = [descriptor]
(output/"index.json").write_text(json.dumps(index) + "\n", encoding="utf-8")
PY
        test "$(skopeo inspect --override-arch arm64 --format '{{.Digest}}' "oci:$tagging:latest")" = "$digest"
        [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ && "$commit" =~ ^[0-9a-f]{40}$ ]]
        key_dir=$WUJI_LAB_PRIVATE_DIR
        [[ "$key_dir" =~ ^/tmp/armada-wuji-ci[.][[:alnum:]]+$ ]]
        trap remove_test_key EXIT
        export COSIGN_PRIVATE_KEY COSIGN_PASSWORD ARMADA_BOOT_FILES=1
        COSIGN_PRIVATE_KEY=$(cat "$key_dir/boot.key")
        COSIGN_PASSWORD=$(cat "$key_dir/password")
        export WUJI_TEST_BOOT_PUBLIC_KEY="$public_dir/boot.pub"
        output="$RUNNER_TEMP/wuji-lab-edl"
        work="$RUNNER_TEMP/wuji-lab-build"
        bash build_files/build-edl-package.sh --source "$GITHUB_WORKSPACE" \
            --oci "$tagging" --manifest-digest "$digest" --source-commit "$commit" \
            --version "$version" --model TB324ZC --work "$work" --output "$output" \
            --origin "ostree-image-signed:docker://ghcr.io/armadaos-freedom/armadaos-freedom:testing"
        manifest="$output/ArmadaOS-Freedom-$version.zip.update.json"
        cosign sign-blob --yes --key env://COSIGN_PRIVATE_KEY --tlog-upload=false \
            --output-signature "$manifest.sig" "$manifest"
        unset COSIGN_PRIVATE_KEY COSIGN_PASSWORD
        python3 -B build_files/make-universal-update-descriptor.py verify --descriptor "$manifest" \
            --signature "$manifest.sig" --trusted-key "$public_dir/boot.pub"
        python3 -B - "$manifest" "$commit" "$digest" <<'PY'
import json, pathlib, sys
doc = json.loads(pathlib.Path(sys.argv[1]).read_text())
assert doc["supportedModels"] == ["TB324ZC"]
assert doc["operations"] == ["install"], doc["operations"]
assert doc["sourceRevision"] == sys.argv[2] and doc["ociDigest"] == sys.argv[3]
assert list(doc["armadaBootCapsules"]) == ["TB324ZC"]
PY
        (cd "$output" && sha256sum -c SHA256SUMS)
        cp -- "$public_dir/boot.pub" "$output/wuji-test-boot.pub"
        printf '%s\n%s\n' "$commit" "$digest" > "$output/source-and-image.txt"
        ;;
    cleanup) remove_test_key ;;
    *) exit 2 ;;
esac

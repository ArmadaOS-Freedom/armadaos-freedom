"""Build and verify the public Freedom index of official Decky ARM64 releases."""

import base64
import json

from . import _io, signature
from .decky_release import ASSET_NAME, DeckyReleaseError, loader_ui, select_release

INDEX_FILENAME = "decky-index.json"
INDEX_KIND = "freedom-decky-index"
MAX_INDEX_BYTES = (
    4 * ((signature.MAX_DOCUMENT_BYTES + 2) // 3)
    + signature.MAX_SIGNATURE_BYTES + 256
)


def build_index(upstream):
    if not isinstance(upstream, list):
        raise DeckyReleaseError("Expected a GitHub release list")
    releases = {}
    for item in upstream:
        if not isinstance(item, dict) or type(item.get("draft")) is not bool:
            raise DeckyReleaseError("Invalid GitHub release entry")
        tag = item.get("tag_name")
        if item["draft"] or not isinstance(tag, str) or not loader_ui(tag):
            continue
        assets = item.get("assets")
        if not isinstance(assets, list) or any(not isinstance(asset, dict) for asset in assets):
            raise DeckyReleaseError(f"Invalid assets for {tag}")
        if not any(asset.get("name") == ASSET_NAME for asset in assets):
            continue
        prerelease = item.get("prerelease")
        track = "preview" if prerelease else "stable"
        release = select_release([item], track=track, require_arm64=True)
        if tag in releases:
            raise DeckyReleaseError(f"Duplicate Decky tag: {tag}")
        releases[tag] = {
            "id": release.release_id,
            "tag_name": tag,
            "published_at": release.published_at,
            "draft": False,
            "prerelease": prerelease,
            "assets": [{
                "name": ASSET_NAME,
                "id": release.asset_id,
                "size": release.size,
                "browser_download_url": release.url,
                "digest": f"sha256:{release.sha256}",
            }],
        }
    if not releases:
        raise DeckyReleaseError("No official Decky ARM64 releases to publish")
    return {"kind": INDEX_KIND, "schemaVersion": 1,
            "releases": [releases[tag] for tag in sorted(releases)]}


def pack_index(document, detached_signature):
    # Keep the signed bytes and signature in the same CDN response.
    payload = {
        "document": base64.b64encode(document).decode("ascii"),
        "signature": detached_signature.strip().decode("ascii"),
    }
    return (json.dumps(payload, separators=(",", ":")) + "\n").encode("ascii")


def load_index(payload, *, trusted_key=signature.DEFAULT_TRUSTED_KEY):
    if not isinstance(payload, bytes) or len(payload) > MAX_INDEX_BYTES:
        raise DeckyReleaseError("Invalid Decky index size")
    try:
        envelope = _io.strict_loads(payload.decode("utf-8"))
        if (not isinstance(envelope, dict) or set(envelope) != {"document", "signature"}
                or not all(isinstance(value, str) for value in envelope.values())):
            raise ValueError("expected a document and signature")
        document = base64.b64decode(envelope["document"], validate=True)
        detached_signature = envelope["signature"].encode("ascii")
        index = signature.load_signed_json(document, detached_signature, trusted_key=trusted_key)
    except (TypeError, ValueError, RecursionError) as error:
        raise DeckyReleaseError(f"Invalid signed Decky index: {error}") from error

    if (set(index) != {"kind", "schemaVersion", "releases"} or index["kind"] != INDEX_KIND
            or type(index["schemaVersion"]) is not int or index["schemaVersion"] != 1
            or not isinstance(index["releases"], list) or not index["releases"]):
        raise DeckyReleaseError("Unsupported Decky index schema or empty release list")
    return index

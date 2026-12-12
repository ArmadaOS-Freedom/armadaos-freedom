#!/usr/bin/env bash
set -euo pipefail

# Keep package-specific stages in their own hash, separate from the shared recipe.
recipe="packages/${1:?package name required}/Containerfile.package"
[[ -f $recipe ]] || recipe=packages/Containerfile
printf '%s\n' "$recipe"

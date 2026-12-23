#!/bin/bash
set -euxo pipefail

# bootc imports this /var file on the initial install. Updates reuse deployed /var.
install -d -m 0755 /var/lib/armada
printf 'stable\n' | install -m 0644 /dev/stdin /var/lib/armada/update-channel

ldconfig -X
test -s /etc/ld.so.cache
ldconfig -p >/dev/null

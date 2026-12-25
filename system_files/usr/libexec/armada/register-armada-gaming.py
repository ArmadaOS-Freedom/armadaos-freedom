#!/usr/bin/python3
"""Register the image copies before Steam starts, without replacing user content."""
from pathlib import Path
import sys

sys.path.insert(0, '/usr/share/decky-plugins/armada-store/py_modules')
from armada_apps.paths import BUNDLE_ROOT, BUNDLED_COMPONENTS, COMPONENT_PARTS


def register(home, root):
    for kind, app_id in BUNDLED_COMPONENTS.items():
        target = root / app_id
        if not target.is_dir():
            continue
        live = home.joinpath(*COMPONENT_PARTS[kind], app_id)
        try:
            live.parent.mkdir(parents=True, exist_ok=True)
            live.symlink_to(target, target_is_directory=True)
        except FileExistsError:
            pass
        except OSError as error:
            print(f'Cannot register {app_id}: {error}', file=sys.stderr)


if __name__ == '__main__':
    register(Path.home(), BUNDLE_ROOT)

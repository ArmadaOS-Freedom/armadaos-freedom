import os
import pwd
from pathlib import Path


def user_name():
    return os.environ.get("DECKY_USER") or "armada"


def user_home():
    env = os.environ.get("DECKY_USER_HOME")
    if env:
        return Path(env)
    try:
        return Path(pwd.getpwnam(user_name()).pw_dir)
    except KeyError:
        return Path("/var/home") / user_name()


def user_ids():
    try:
        entry = pwd.getpwnam(user_name())
    except KeyError:
        return None
    return entry.pw_uid, entry.pw_gid


def apps_dir():
    return user_home() / "Applications"


def plugins_dir():
    return user_home() / "homebrew/plugins"


# Where each component kind lives under the user's home, one folder per app id.
COMPONENT_PARTS = {
    # Steam reads compatibility tools only from its own root.
    "compattool": (".local", "share", "Steam", "compatibilitytools.d"),
    # Must match the user driver folder in /usr/lib/armada/armada_turnip.py.
    "turnip": (".local", "share", "armada", "turnip"),
}


def component_dir(kind):
    return user_home().joinpath(*COMPONENT_PARTS[kind])


BUNDLE_ROOT = Path("/run/armada/gaming")
IMAGE_BUNDLE_ROOT = Path("/usr/share/armada/gaming")
STORE_TURNIP_PARENT = Path("/var/lib/armada-gaming")
BUNDLED_COMPONENTS = {"compattool": "armada-proton", "turnip": "armada-turnip"}


def image_component_dir(kind, app_id):
    if not app_id or BUNDLED_COMPONENTS.get(kind) != app_id:
        return None
    target = IMAGE_BUNDLE_ROOT / app_id
    return target if target.is_dir() else None


def bundled_component(kind, app_id):
    if not app_id or BUNDLED_COMPONENTS.get(kind) != app_id:
        return None
    target = BUNDLE_ROOT / app_id
    return target if (target / ".armada-version").is_file() else None


def bundled_version(kind, app_id):
    target = bundled_component(kind, app_id)
    if target is not None:
        try:
            if (component_dir(kind) / app_id).readlink() == target:
                return (target / ".armada-version").read_text(encoding="ascii").strip()
        except OSError:
            pass
    return None


def state_root():
    # Root-owned so state writes never touch user-writable directories.
    from .profile import profile
    env = os.environ.get(profile.env + "_STATE_DIR")
    if env:
        return Path(env)
    return Path("/var/lib") / profile.name


def plugin_dir():
    env = os.environ.get("DECKY_PLUGIN_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2]


def bundled_plugins_dir():
    # Where the image keeps the plugins boot sync copies into homebrew.
    env = os.environ.get("ARMADA_BUNDLED_PLUGINS")
    if env:
        return Path(env)
    return Path("/usr/share/decky-plugins")

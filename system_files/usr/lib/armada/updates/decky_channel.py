"""Select the Decky Loader track from the effective Freedom update channel."""

import armada_os


class ChannelChangedError(RuntimeError):
    """The update channel was changed while a Decky payload was downloading."""


def track_for_os(channel: str) -> str:
    return "preview" if channel in ("beta", "preview", "testing") else "stable"


def current_track() -> str:
    _, channel = armada_os.update_target(timeout=10)
    return track_for_os(channel)


if __name__ == "__main__":
    print(current_track())

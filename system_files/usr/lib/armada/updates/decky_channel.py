"""Select the Decky Loader track from the effective Freedom update channel."""

import sys

import armada_os

from . import channel_selection


class ChannelChangedError(RuntimeError):
    """The update channel was changed while a Decky payload was downloading."""

    def __init__(self, track: str) -> None:
        super().__init__("Update channel changed. Check for Decky Loader updates again.")
        self.track = track


class ChannelLookupError(RuntimeError):
    """The effective update channel could not be determined."""


def track_for_os(channel: str) -> str:
    if channel == "stable":
        return "stable"
    if channel in ("beta", "preview", "testing"):
        return "preview"
    raise ChannelLookupError("Could not determine the system update channel.")


def current_track() -> str:
    try:
        selected = channel_selection.read_selected_channel(
            channel_selection.DEFAULT_STATE_PATH, allow_empty=True,
        )
    except (OSError, ValueError) as error:
        raise ChannelLookupError(f"Could not read the selected system update channel: {error}") from error
    if selected is not None:
        return track_for_os(selected)

    repository, channel = armada_os.update_target(timeout=10)
    if not repository:
        raise ChannelLookupError("Could not determine the system update channel.")
    return track_for_os(channel)


if __name__ == "__main__":
    try:
        print(current_track())
    except ChannelLookupError as error:
        print(f"decky_channel: {error}", file=sys.stderr)
        sys.exit(1)

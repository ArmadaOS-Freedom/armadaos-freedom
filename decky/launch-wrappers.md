# Launch wrappers for Decky plugins

A Decky plugin can put a wrapper in front of every game without editing Steam launch options. In `plugin.json`, declare:

```json
{
  "armada": { "launch": { "wrapper": "~/.local/share/my-plugin/launch.sh" } }
}
```

`~/` means the Steam user's home, a relative path starts in the plugin directory, and an absolute path is used as written. The declaration and Decky loader settings are read from regular JSON files in `~/homebrew`; symlinked metadata files or Decky subdirectories are ignored. A disabled or removed plugin, or a missing or non-executable wrapper, is skipped. If existing Decky settings cannot be read or their disabled list is invalid, the game launches without plugin wrappers.

`armada-game-launch` dispatches only in the unprivileged launch. Wrappers run in plugin directory order, then the launcher applies its normal per-game settings and starts the original command. Each wrapper must preserve the environment and pass the exact argument vector on with `exec "$@"`. Keep per-game choices in the plugin and pass through for games where it is not configured. If a wrapper starts and then fails, the launch stops; a wrapper should tolerate running twice if the game still has an old launch option.

## Detecting support and migrating launch options

`/usr/share/armada/plugin-features` contains one feature name per line. When it lists `launch.wrapper`, don't add or repair Steam launch options for the plugin wrapper. When the file or feature is absent, the plugin can use its previous Steam launch-option integration.

Armada Control can use the read-only OS module `/usr/lib/armada/armada_launch_plugins.py`: call `declared(USER_HOME)` using the Steam user's home, not the backend process's home. Each declaration contains `name`, `wrapper`, `path` and `disabled`. Pass each declaration to `launch_option_tokens(plugin)` to get the exact legacy tokens that can be removed. Include disabled and unavailable wrappers in migration: an old prefix should not keep invoking them. The metadata API does not inspect wrapper files or run them. There is no privileged dispatch API.

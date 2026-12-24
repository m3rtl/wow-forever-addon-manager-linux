# Forever Addons (Decky plugin)

Shows the state of your WoW: Forever addons in the Quick Access menu of the Steam Deck and updates them with one button. The plugin only calls the [WoW Forever Addon-Manager](https://github.com/m3rtl/wow-forever-addon-manager-linux); it has no addon logic of its own and runs without root.

**Status: not yet tested on a real Steam Deck.** The backend has automated tests and the plugin builds, but nobody has run it inside Decky yet. It is not in the plugin store.

## Requirements

- The addon manager is installed on the Deck and was set up once in desktop mode.
- The plugin finds it through its start menu entry, in `~/Applications`, `~/.local/bin`, `~/Downloads`, `~/Desktop`, the home folder, on the `PATH` or as a Flatpak. Otherwise you choose the file in the plugin.

## Build

```sh
cd decky
npx pnpm@9 install --frozen-lockfile
npx pnpm@9 run build
```

For a manual installation, zip a folder `forever-addons` with `dist/index.js`, `main.py`, `plugin.json`, `package.json`, `README.md` and `LICENSE`, and install the zip through Decky's developer options.

## Notes

- While WoW is running nothing is updated.
- Logs: `~/homebrew/logs/forever-addons/` (the folder name follows the plugin folder).
- The plugin was written with the help of AI (Claude).

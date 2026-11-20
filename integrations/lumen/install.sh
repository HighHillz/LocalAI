#!/bin/sh
#
# Hook lumen-agent into a Lumen desktop. Everything is a symlink back into this
# repo, so a git pull here updates the integration; rerunning is harmless.
#
#   ~/.local/bin/lumen-agent-toggle               -> scripts/toggle-window.sh
#   ~/.config/hypr/modules/lumen-agent.lua        -> Super+A bind + window rule
#   ~/.config/lumen/spaces.d/lumen-agent.json     -> "Agent" row on Lumen's Workspaces page
#
# Lumen loads hypr/modules/private.lua (local-only, never committed) if it
# exists; this adds one require line to it so Hyprland picks the module up.
set -eu

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
cfg="${XDG_CONFIG_HOME:-$HOME/.config}"

mkdir -p "$HOME/.local/bin" "$cfg/hypr/modules" "$cfg/lumen/spaces.d"
ln -sfn "$repo/scripts/toggle-window.sh" "$HOME/.local/bin/lumen-agent-toggle"
ln -sfn "$here/lumen-agent.lua" "$cfg/hypr/modules/lumen-agent.lua"
ln -sfn "$here/lumen-agent.json" "$cfg/lumen/spaces.d/lumen-agent.json"

private="$cfg/hypr/modules/private.lua"
line='pcall(require, "modules.lumen-agent")'
if ! grep -qxF "$line" "$private" 2>/dev/null; then
	printf '%s\n' "$line" >>"$private"
fi

hyprctl reload >/dev/null 2>&1 || true
echo "lumen-agent: linked into Lumen (Super+A)."

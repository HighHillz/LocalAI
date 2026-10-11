#!/bin/sh
#
# Show or hide the agent's chat window. The window is a floating kitty that
# lives in special:agent (see the "lumen-agent" window rule), so hiding it keeps
# the conversation: the first press starts the chat, later presses toggle the
# special workspace. Quitting the chat (Ctrl+D) closes the window, and the next
# press starts a fresh one. Bound to Super+A.

class="lumen-agent"
agent="$(dirname "$(readlink -f "$0")")/../.venv/bin/lumen-agent"

if hyprctl clients -j | jq -e --arg c "$class" 'any(.[]; .class == $c)' >/dev/null; then
	hyprctl dispatch 'hl.dsp.workspace.toggle_special("agent")' >/dev/null
else
	# If the agent dies with an error, hold the window so the message can be read.
	exec kitty --class "$class" --title "Lumen Agent" sh -c \
		'"$1" || { printf "\nlumen-agent exited with an error. Press Enter to close. "; read -r _; }' sh "$agent"
fi

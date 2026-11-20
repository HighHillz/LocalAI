-- Lumen integration for lumen-agent: the Super+A toggle and the chat window rule.
-- install.sh links this file to ~/.config/hypr/modules/lumen-agent.lua and has
-- Lumen's local-only hypr/modules/private.lua require it.

-- Super+A shows or hides the chat (scripts/toggle-window.sh, linked into ~/.local/bin).
hl.bind("SUPER + A", hl.dsp.exec_cmd(os.getenv("HOME") .. "/.local/bin/lumen-agent-toggle")) -- Agent

-- A centred floating kitty parked in its own special workspace, so it can be
-- hidden without ending the conversation.
hl.window_rule({
    name      = "lumen-agent",
    match     = { class = "^lumen-agent$" },
    float     = true,
    size      = "900 620",
    center    = true,
    workspace = "special:agent",
})

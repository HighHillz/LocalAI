# lumen-agent

A local assistant for the Lumen desktop. It runs on Ollama, entirely on this
machine, and reaches your files and system through small, separately sandboxed
tool servers ([MCP](https://modelcontextprotocol.io)).

## Setup

```sh
cd ~/Projects/lumen-agent
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
ollama pull qwen3:4b-instruct

mkdir -p ~/.config/lumen-agent
cp config.example.toml ~/.config/lumen-agent/config.toml   # then edit the allowed folders
```

Ollama should run with flash attention and a q8_0 context cache, which lets the
model fit fully on a 6 GB GPU at a 16k context:

```sh
sudo mkdir -p /etc/systemd/system/ollama.service.d
printf '[Service]\nEnvironment="OLLAMA_FLASH_ATTENTION=1"\nEnvironment="OLLAMA_KV_CACHE_TYPE=q8_0"\n' \
  | sudo tee /etc/systemd/system/ollama.service.d/override.conf
sudo systemctl daemon-reload && sudo systemctl restart ollama
```

## Use

```sh
.venv/bin/lumen-agent                       # chat; /tools lists tools, /reset clears
.venv/bin/lumen-agent ask "what's using my memory?"
```

### Money

Say it the way you'd tell a person:

```
I spent 50 Rs on coffee today
Transferred 5000 to Dhan for fund setup yesterday
the bus fare should be from my wallet
delete the movie ticket
```

The model only picks out what you said. Python works out the date, the category
(from your past transactions, then keywords) and the account (`default_account`
in the config unless you name one). You then see the finished record, with
guesses marked, and answer `y`, `n`, or what to change ("from my wallet").

`lumen-agent journal` lists every change it proposed and what you said to it. The
file is `~/.local/share/lumen-agent/journal.jsonl`; it stays on this machine, only
you can read it, and it holds your own words and amounts, so don't commit it.
Corrected entries are good candidates for `evals/transactions.json`.

Ask about it the same way: "how did this month go?", "did I spend more on food
than last month?", "did I make a profit on the funds I sold?". Python works out
every figure, including spending against your usual (the median of the last
`usual_months`) and profit or loss on a sale (a Withdrawal and the "Stocks &
Funds" Income after it). A month that isn't over is compared with the same days
of the others. If an answer has a number no tool gave, the model gets one more
try, then the number is flagged. Turn this off with `check_numbers = false`.

### The sheet's scripts

`apps-script/` holds the code that runs on Google's side. After changing
`finance-api.gs`, paste it into the Lumen Finance API project, save, then
**Deploy → Manage deployments → Edit → Version: New version → Deploy**, which
keeps the same URL. `form.gs` and `form-index.html` are the phone form, in the
script attached to the spreadsheet (there the page is called `index`).

Deleted transactions move to a `Deleted` tab, which is created on first use.

### Super+A

`scripts/toggle-window.sh` opens the chat in a floating kitty window and is bound
to Super+A in `~/.config/hypr/modules/binds.lua`. The window sits in the
`special:agent` workspace (the `lumen-agent` rule in `window_rules.lua`), so
pressing Super+A again hides it and keeps the conversation. Ctrl+D ends the chat
and closes the window.

## How it stays safe

- **Folder allow-list.** The file tools only see the folders in `[files] allowed`.
  Paths are fully resolved first, so `..` and symlinks can't lead outside.
- **Approval gate in code, not in the prompt.** Every tool is marked read-only or
  not by its server. The agent asks you before running any tool that isn't
  read-only, and shows the exact arguments. Declining means the call never
  reaches the server. Changes to the finance sheet are planned first, and the tool
  that saves the plan is hidden from the model, so what you approve is what is written.
- **System tools only read.** They report load, memory, disk, failed services and
  what could be cleaned up. They suggest commands; they never run `sudo`.
- **No credentials in the repo.** Keys (such as a Google service account) go in
  `~/.config/lumen-agent/`, and `.gitignore` blocks the usual key file names.

## Layout

```
src/lumen_agent/
  config.py          settings from ~/.config/lumen-agent/config.toml
  agent.py           the loop: model ↔ tools, approval gate, output caps
  dates.py           "last Friday" → a date
  journal.py         record of proposed changes and your answers
  insights.py        comparisons, usual spending and fund sales, worked out in Python
  alerts.py          daily desktop alerts for medicines close to expiry
  cli.py             terminal front end
  servers/files.py   MCP server: files inside the allowed folders
  servers/system.py  MCP server: read-only system checks
  servers/finance.py MCP server: the finance sheet, through its Apps Script web app
  servers/medicine.py MCP server: the medicine expiry sheet, through its Apps Script web app
apps-script/         the Google Apps Script behind the finance sheet and phone form
evals/               sentences and questions run through the real model on a made-up sheet
scripts/toggle-window.sh  show or hide the chat window (Super+A)
systemd/             the user timer that runs alerts.py at 09:00
tests/               sandbox, approval gate, prompt, date, finance, insights, medicine and alert tests (pytest)
```

## Model choice

Benchmarked on an RTX 4050 (6 GB) at a 16k context:

| Model | Speed | Notes |
|---|---|---|
| `qwen3:4b-instruct` | ~47 tok/s, 100% GPU | **Default.** Answers directly; a typical request takes 2–12 s |
| `qwen3:4b` | ~50 tok/s, 100% GPU | Always reasons first (`think=false` doesn't stop it), so requests take 30 s to 2 min |
| `qwen3:8b` | ~14 tok/s, 71% GPU | Doesn't fit in 6 GB at this context |

Small models are unreliable at date arithmetic, so the system prompt includes a
table of the next 14 days to read dates from. Genuinely ambiguous phrases
("next Tuesday") can still resolve either way; calendar writes will go through
the approval gate, where you see the date before it's saved.

## Roadmap

1. Google Sheets tool: a service account that can only see sheets you share with it
2. Google Calendar tool: one calendar shared with the same service account
3. Local calendar: through the Lumen pill's IPC (`qs ipc call pill ...`), not the events file
4. A long-running service plus an "Ask" surface in the Lumen pill

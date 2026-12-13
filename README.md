# 🏠 Household Reminders

A Telegram bot that reminds everyone at home about recurring chores:
taking out the bins, clearing the fridge, changing the sheets, watering the plants…

When someone taps **✅ Done**, the others are notified and the reminders stop.
No more "did anyone take the bins out?".

> 🇬🇧 English and 🇫🇷 French: everyone picks their language at the first `/start`. Self-hosted, runs anywhere Docker does.

---

## How it works

1. Someone creates a **household** with `/create` and shares the **invite link** with the others.
2. Anyone can add **reminders** with `/new`: what, how often, at what time.
3. At the chosen time, the whole household gets:

   > 🔔 **Take out the bins: collection tomorrow morning**
   >
   > `✅ Done!` `⏭️ Not this time`

4. The first person to answer lets everyone else know, each in their own language. If nobody answers, the bot follows up.

### Frequencies

Daily · weekly · every 2 weeks · monthly · every N days.
Forever, or only a set number of times (e.g. 4 weeks for a course of treatment): after the last one, the reminder removes itself.

### Follow-ups when nobody answers

| Mode | Good for | Behaviour |
|---|---|---|
| 📅 Every day | fridge, sheets, plants… | one message a day at the chosen time, until it's done |
| ⚡ Every hour | bins, anything that can't wait | one message an hour until 11 pm, on that day only |

*Bins tip: set the reminder for the **evening before** collection, around 7 pm, in ⚡ mode.*

### Commands

| Command | |
|---|---|
| `/reminders` | List reminders, tick one ✅, delete 🗑️, add ➕ |
| `/new` | Add a reminder |
| `/stats` | Who did what, over the last 30 days or 12 months |
| `/create` | Create a household |
| `/join CODE` | Join a household (or just open the invite link) |
| `/leave` | Leave the household |
| `/language` | Switch between English and French |
| `/cancel` | Cancel what you're typing |
| `/help` | Help |

---

## Run your own bot

You need a machine with Docker (a small VPS or a Raspberry Pi is plenty).

**1. Create the bot on Telegram**

Talk to [@BotFather](https://t.me/BotFather), send `/newbot`, pick a name.
It gives you a **token** like `123456789:AAH…`. Keep it secret.

**2. Start it**

```bash
mkdir reminders && cd reminders
curl -O https://raw.githubusercontent.com/tarbib/master_bin_bot/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/tarbib/master_bin_bot/main/.env.example
nano .env                 # paste your token after TELEGRAM_TOKEN=
docker compose up -d
```

That's it. Open your bot in Telegram and send `/start`.

**Update**

```bash
docker compose pull && docker compose up -d
```

**Logs**

```bash
docker compose logs -f
```

### Configuration (`.env`)

| Variable | Required | Default | |
|---|---|---|---|
| `TELEGRAM_TOKEN` | yes | | Token from @BotFather |
| `TZ` | no | `Europe/Paris` | Time zone used for reminders |

### Data and backups

Everything lives in two files: `data/state.json` (households, first names, Telegram user IDs, reminders,
and who ticked what over the last 12 months for `/stats`) and `data/prefs.json` (each person's language).
To back up, copy the `data/` folder.

The bot stores nothing else and only talks to the Telegram API.

---

## Development

```bash
pip install -r requirements.txt
TELEGRAM_TOKEN=xxx DATA_DIR=./data SCHEDULES_FILE=./schedules.json python bin_bot.py
```

Or with Docker: `docker build -t reminders . && docker run --env-file .env -v ./data:/app/data reminders`.

All the code is in [`bin_bot.py`](bin_bot.py): one commented file.
To add a language, copy a block of `TEXTS` at the top, translate it and add it to `LANGS`.
Every push to `main` publishes `ghcr.io/tarbib/master_bin_bot:latest`;
a `v1.2.3` tag also publishes `:1.2.3`.

> `schedules.json` and `migrate()` only convert data from the old bins-only version.
> A fresh install doesn't need them.

### Limits (on purpose, to keep it simple)

- A person belongs to one household.
- To change a reminder, delete it and create it again.
- Reminder times from 6 am to 11 pm.

## License

[MIT](LICENSE)

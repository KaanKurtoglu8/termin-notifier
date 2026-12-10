# Heilbronn Ausländerbehörde Termin Notifier

Sends you a Telegram message when a new appointment day for
**residence permit → issue of a residence permit** opens up within the next
120 days on <https://www.etermin.net/qtermin-stadtheilbronn-abh?lang=en>.

Runs on GitHub Actions every 30 minutes. No browser is needed: the script calls the same
JSON endpoint the booking page uses (`/api/timeslots`), usually with a single request per run.

Example alert:

```
🚨 New Ausländerbehörde Heilbronn appointment!
Issue of a residence permit

Earliest: Wed 23.06.2027 (in 195 days)
Times: 09:50, 10:10, 10:30, 10:50
Other days within 120 days: 24.06 🆕, 28.06

👉 Book now
```

You only get a message when a day appears inside the window that wasn't there on the
previous check, so the same day never triggers twice in a row. If it gets booked and then
frees up again, you're notified again.

## Setup

### 1. Create the Telegram bot

1. In Telegram, open **@BotFather** → send `/newbot` → pick a name and a username.
2. Copy the **token** it gives you (looks like `123456789:AA...`).
3. Open your new bot and press **Start** (or send it any message). A bot can't message
   you by your @username until you've written to it first.

### 2. Find your chat ID

```powershell
$env:TELEGRAM_BOT_TOKEN = "<your token>"; python termin_bot.py --chat-id
```

It prints something like `chat id: 123456789   (@kaankurtoglu8)`. That number is your chat ID.

### 3. Put it on GitHub

Push this folder to a new GitHub repository, public or private.

The workflow runs every 30 minutes (`4-59/30 * * * *` in `.github/workflows/check-termin.yml`).
That's about 1,440 runs a month. Every run counts as at least 1 Actions minute, so it fits in
the 2,000 free minutes a private repo gets each month. On a public repo Actions minutes are
free, so you could go down to every 10 minutes (`4-59/10 * * * *`).

The token and chat ID live in encrypted secrets, so they're never visible, even in a public repo.

### 4. Add the secrets

Repo → **Settings → Secrets and variables → Actions → New repository secret**:

| Name                 | Value          |
| -------------------- | -------------- |
| `TELEGRAM_BOT_TOKEN` | the bot token  |
| `TELEGRAM_CHAT_ID`   | your chat ID   |

Optional: under the **Variables** tab, add `WINDOW_DAYS` (for example `90`) to change the 120-day window.

### 5. Test it

Repo → **Actions → Check Heilbronn ABH Termin → Run workflow**. A manual run always sends the
current status, for example "no slot within 120 days, earliest: Wed 23.06.2027", so you know
it works. After that it runs on its own.

## Running locally

```powershell
python termin_bot.py --dry-run --status      # print the current status, send nothing
```

```powershell
$env:WINDOW_DAYS = "200"; python termin_bot.py --dry-run   # preview what an alert looks like
```

## Good to know

- **Timing:** GitHub doesn't guarantee schedule times. Runs are often a few minutes late,
  and during busy periods some are skipped.
- **State:** `state.json` stores the days seen on the last check. The workflow commits it
  only when it changes. These commits also keep the repo "active": GitHub pauses
  scheduled workflows in public repos after 60 days without activity. If that ever happens,
  re-enable the workflow in the Actions tab.
- **Breakage:** if eTermin changes its API, runs start failing and GitHub emails you about
  the failed workflow. The service ID (`144511`) and other settings are at the top of
  `termin_bot.py`.

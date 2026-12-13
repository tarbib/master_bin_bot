"""
Household Reminders: a Telegram bot for recurring chores.

A household = people (who join with an invite link) + a list of recurring
reminders: take out the bins, clear the fridge, change the sheets...

Each reminder has a frequency, a time and a follow-up mode:
  • "day"  : one message a day at the chosen time, until someone answers
  • "hour" : one message an hour from the chosen time, on that day only
             (for things that can't wait, like the bins)

Data, in DATA_DIR:
  state.json  { "<code>": { "name": "...", "users": {"<user_id>": "<first name>"},
                            "tasks": {"<task_id>": {...see below...}} } }
  prefs.json  { "<user_id>": "en" | "fr" }   each person's language

Each ✅ is logged in the household's "history" (kept 12 months) for /stats.
⏭️ is only a notice: it isn't logged.
"""

import calendar
import json
import logging
import os
import secrets
import string
import warnings
from collections import Counter
from datetime import date, datetime, timedelta
from html import escape as h
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import BotCommand, BotCommandScopeChat, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Kb
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler,
    ConversationHandler, MessageHandler, filters,
)

# ── Configuration ─────────────────────────────────────────────────────────────

TZ         = ZoneInfo(os.getenv("TZ") or "Europe/Paris")
DATA_DIR   = Path(os.getenv("DATA_DIR", "/app/data"))
STATE_FILE = DATA_DIR / "state.json"
PREFS_FILE = DATA_DIR / "prefs.json"

JOB_INTERVAL = 300   # Check reminders every 5 minutes (each one is sent once per day / hour)
JOB_FIRST    = 30    # First check 30 seconds after start
CONV_TIMEOUT = 600   # An abandoned question (/new...) expires after 10 minutes
HISTORY_DAYS = 366   # How long ✅ are kept for /stats
STATS_PERIODS = (30, 365)

HTML = ParseMode.HTML
END  = ConversationHandler.END

# Conversation steps
T_NAME, T_FREQ, T_WEEKDAY, T_START, T_NDAYS, T_MONTHDAY, T_HOUR, T_NAG, T_COUNT = range(9)
J_NAME, F_NAME = range(2)

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)   # don't log every Telegram poll
logger = logging.getLogger(__name__)

# Our conversations mix text input and buttons, so per_message=False is intended.
warnings.filterwarnings("ignore", message="If 'per_message=False'")


# ── Texts ──────────────────────────────────────────────────────────────────────
# To add a language: copy a block, translate it, add it to LANGS.

LANGS        = {"en": "🇬🇧 English", "fr": "🇫🇷 Français"}
DEFAULT_LANG = "en"

TEXTS = {
"en": {
    "days":       ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "days_short": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hour":       "{h}:00",
    "someone":    "Someone",

    "cmd_reminders": "See and manage reminders",
    "cmd_new":       "Add a reminder",
    "cmd_stats":     "Who did what",
    "cmd_create":    "Create a household",
    "cmd_join":      "Join a household with a code",
    "cmd_leave":     "Leave the household",
    "cmd_language":  "Change language",
    "cmd_help":      "Help",
    "cmd_cancel":    "Cancel what you're typing",

    "language_set": "✅ English",
    "welcome": (
        "👋 <b>Welcome!</b>\n\n"
        "This bot reminds everyone at home about recurring chores: taking out the bins, "
        "clearing the fridge, changing the sheets…\n"
        "When someone taps ✅, the others are notified and the reminders stop.\n\n"
        "To get started:\n"
        "• /create to create your household\n"
        "• or open the invite link someone sent you"),
    "help": (
        "🏠 <b>Household reminders</b>\n\n"
        "/reminders — See, tick, delete reminders\n"
        "/new — Add a reminder (bins, fridge, sheets...)\n"
        "/stats — Who did what\n\n"
        "/create — Create a household\n"
        "/join &lt;code&gt; — Join a household\n"
        "/leave — Leave the household\n"
        "/language — Change language\n"
        "/cancel — Cancel what you're typing\n\n"
        "When a reminder arrives, tap ✅ or ⏭️: the whole household is notified and follow-ups stop."),
    "no_group": "You're not in a household yet.\n/create to create one, or open the invite link someone sent you.",
    "cancelled": "❌ Cancelled.",
    "empty_retry": "That's empty, try again:",
    "number_between": "Enter a number from {min} to {max}:",
    "stale_button": "This button has expired. /reminders",
    "not_member": "You're no longer in this household.",

    "already_in": "You're already in the household <b>{name}</b>. /leave first.",
    "create_ask_name": "🏠 What's the household's name?\n/cancel to cancel",
    "created": ("🎉 Household <b>{name}</b> created!\n\n"
                "📨 Send this link to the other members:\n{link}\n\n"
                "Then add a first reminder: /new"),
    "join_usage": "Usage: /join <code>",
    "code_not_found": "❌ Code <code>{code}</code> not found.",
    "already_in_this": "You're already in this household. /reminders",
    "join_ask_name": "🏠 Joining <b>{name}</b>. What's your first name?",
    "join_failed": "❌ Couldn't join this household.",
    "joined": "✅ Welcome to <b>{name}</b>, {who}!\n/reminders to see the reminders.",
    "member_joined": "👋 <b>{who}</b> joined the household.",
    "leave_confirm": "Leave the household <b>{name}</b>? You won't get its reminders any more.",
    "btn_leave": "👋 Yes, leave",
    "btn_no": "↩️ No",
    "stay": "OK, you're staying.",
    "left": "👋 You left the household.",
    "member_left": "👋 <b>{who}</b> left the household.",

    "list_invite": "📨 Invite: {link}",
    "list_empty": "No reminders yet. Add one with the button below.",
    "list_footer": "<i>✅ = done (the current reminder, or the next one if you're early)</i>",
    "btn_new": "➕ New reminder",
    "task_gone": "This reminder no longer exists.",
    "delete_confirm": "Delete the reminder <b>{name}</b> for the whole household?",
    "btn_delete": "🗑️ Yes, delete",
    "deleted": "Deleted.",
    "member_deleted": "🗑️ <b>{who}</b> deleted the reminder: {name}",
    "already_done": "Already done ✅",
    "already_done_msg": "✅ Already done: {name}",
    "done_by": "✅ {name} — done by <b>{who}</b>",
    "skipped_by": "⏭️ {name} — skipped by <b>{who}</b>",
    "member_done": "✅ <b>{who}</b> did: {name}{early}",
    "member_skipped": "⏭️ <b>{who}</b> skipped: {name}{early}",
    "early": " (early, for {date})",

    "reminder_late": "⏳ Due {date}, still not done.",
    "btn_done": "✅ Done!",
    "btn_skip": "⏭️ Not this time",
    "when_waiting": "⏳ waiting since {date}",
    "when_today": "📌 today at {hour}",
    "when_next": "📅 next: {date}",

    "every_day": "every day",
    "every_week": "every {wd}",
    "every_2_weeks": "every other {wd}",
    "every_n_weeks": "every {n} weeks on {wd}",
    "every_n_days": "every {n} days",
    "every_month": "on day {d} of each month",
    "recurrence": "{freq} at {hour} · {nag}",
    "nag_day": "follow-up every day",
    "nag_hour": "follow-up every hour",
    "until": "until {date}",

    "new_intro": ("🆕 <b>New reminder</b> for the whole household\n\n"
                  "What needs doing?\n"
                  "<i>e.g. Take out the recycling, Clear old leftovers from the fridge…</i>\n\n"
                  "/cancel to cancel"),
    "ask_freq": "🔁 How often?",
    "freq_1": "Every day",
    "freq_7": "Every week",
    "freq_14": "Every 2 weeks",
    "freq_month": "Every month",
    "freq_n": "Every N days…",
    "ask_monthday": "📆 Which day of the month? (1 to 31)",
    "ask_ndays": "Every how many days? (e.g. 3)",
    "ask_weekday": "📆 Which day of the week?",
    "ask_next": "📆 Next time is:",
    "ask_hour": "⏰ What time should the reminder be sent?",
    "ask_nag": "🔁 If nobody answers:",
    "nag_day_btn": "📅 Remind every day until it's done",
    "nag_hour_btn": "⚡ Remind every hour, that day only",
    "ask_count": "🔢 How many times? Type a number (e.g. 4), or:",
    "count_forever_btn": "♾️ No end",
    "reminder_last": "🏁 Last time",
    "finished": "\n🏁 That was the last time, the reminder is removed.",
    "task_created": "✅ Reminder created for the whole household:\n{summary}\n📅 First reminder: {date}\n\n/reminders to see the list.",
    "member_added": "🆕 <b>{who}</b> added a reminder:\n{summary}",

    "stats_title": "📊 <b>Stats · {name}</b>",
    "stats_30": "Last 30 days",
    "stats_365": "Last 12 months",
    "stats_by_task": "<b>By reminder</b>",
    "stats_task_line": "• {name}: {people}",
    "stats_empty": "Nothing done yet. Every ✅ counts from now on.",
},
"fr": {
    "days":       ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"],
    "days_short": ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"],
    "hour":       "{h}h",
    "someone":    "Quelqu'un",

    "cmd_reminders": "Voir et gérer les rappels",
    "cmd_new":       "Ajouter un rappel",
    "cmd_stats":     "Qui a fait quoi",
    "cmd_create":    "Créer un foyer",
    "cmd_join":      "Rejoindre un foyer avec un code",
    "cmd_leave":     "Quitter le foyer",
    "cmd_language":  "Changer de langue",
    "cmd_help":      "Aide",
    "cmd_cancel":    "Annuler la saisie en cours",

    "language_set": "✅ Français",
    "welcome": (
        "👋 <b>Bienvenue !</b>\n\n"
        "Ce bot rappelle à tout le foyer les tâches qui reviennent : sortir les poubelles, "
        "vider le frigo, changer les draps…\n"
        "Quand quelqu'un répond ✅, les autres sont prévenus et les relances s'arrêtent.\n\n"
        "Pour commencer :\n"
        "• /create pour créer votre foyer\n"
        "• ou ouvrez le lien d'invitation qu'on vous a envoyé"),
    "help": (
        "🏠 <b>Rappels du foyer</b>\n\n"
        "/reminders — Voir, cocher, supprimer les rappels\n"
        "/new — Ajouter un rappel (poubelles, frigo, draps...)\n"
        "/stats — Qui a fait quoi\n\n"
        "/create — Créer un foyer\n"
        "/join &lt;code&gt; — Rejoindre un foyer\n"
        "/leave — Quitter le foyer\n"
        "/language — Changer de langue\n"
        "/cancel — Annuler la saisie en cours\n\n"
        "Quand un rappel arrive, répondez ✅ ou ⏭️ : tout le foyer est prévenu et les relances s'arrêtent."),
    "no_group": "Vous n'êtes dans aucun foyer.\n/create pour en créer un, ou ouvrez le lien d'invitation qu'on vous a envoyé.",
    "cancelled": "❌ Annulé.",
    "empty_retry": "C'est vide, réessayez :",
    "number_between": "Entrez un nombre entre {min} et {max} :",
    "stale_button": "Ce bouton n'est plus valide. /reminders",
    "not_member": "Vous n'êtes plus dans ce foyer.",

    "already_in": "Vous êtes déjà dans le foyer <b>{name}</b>. /leave d'abord.",
    "create_ask_name": "🏠 Quel nom pour ce foyer ?\n/cancel pour annuler",
    "created": ("🎉 Foyer <b>{name}</b> créé !\n\n"
                "📨 Envoyez ce lien aux autres membres :\n{link}\n\n"
                "Puis ajoutez un premier rappel : /new"),
    "join_usage": "Usage : /join <code>",
    "code_not_found": "❌ Code <code>{code}</code> introuvable.",
    "already_in_this": "Vous êtes déjà dans ce foyer. /reminders",
    "join_ask_name": "🏠 Rejoindre <b>{name}</b>. Quel est votre prénom ?",
    "join_failed": "❌ Impossible de rejoindre ce foyer.",
    "joined": "✅ Bienvenue dans <b>{name}</b>, {who} !\n/reminders pour voir les rappels.",
    "member_joined": "👋 <b>{who}</b> a rejoint le foyer.",
    "leave_confirm": "Quitter le foyer <b>{name}</b> ? Vous ne recevrez plus ses rappels.",
    "btn_leave": "👋 Oui, quitter",
    "btn_no": "↩️ Non",
    "stay": "OK, vous restez dans le foyer.",
    "left": "👋 Vous avez quitté le foyer.",
    "member_left": "👋 <b>{who}</b> a quitté le foyer.",

    "list_invite": "📨 Inviter : {link}",
    "list_empty": "Aucun rappel pour l'instant. Ajoutez-en un avec le bouton ci-dessous.",
    "list_footer": "<i>✅ = fait (le rappel en cours, ou le prochain si vous êtes en avance)</i>",
    "btn_new": "➕ Nouveau rappel",
    "task_gone": "Ce rappel n'existe plus.",
    "delete_confirm": "Supprimer le rappel <b>{name}</b> pour tout le foyer ?",
    "btn_delete": "🗑️ Oui, supprimer",
    "deleted": "Supprimé.",
    "member_deleted": "🗑️ <b>{who}</b> a supprimé le rappel : {name}",
    "already_done": "Déjà fait ✅",
    "already_done_msg": "✅ Déjà fait : {name}",
    "done_by": "✅ {name} — fait par <b>{who}</b>",
    "skipped_by": "⏭️ {name} — passé par <b>{who}</b>",
    "member_done": "✅ <b>{who}</b> a fait : {name}{early}",
    "member_skipped": "⏭️ <b>{who}</b> a passé : {name}{early}",
    "early": " (en avance, pour {date})",

    "reminder_late": "⏳ Prévu {date}, toujours pas fait.",
    "btn_done": "✅ C'est fait !",
    "btn_skip": "⏭️ Pas cette fois",
    "when_waiting": "⏳ en attente depuis {date}",
    "when_today": "📌 aujourd'hui à {hour}",
    "when_next": "📅 prochain : {date}",

    "every_day": "tous les jours",
    "every_week": "chaque {wd}",
    "every_2_weeks": "un {wd} sur deux",
    "every_n_weeks": "un {wd} toutes les {n} semaines",
    "every_n_days": "tous les {n} jours",
    "every_month": "le {d} de chaque mois",
    "recurrence": "{freq} à {hour} · {nag}",
    "nag_day": "relance chaque jour",
    "nag_hour": "relance toutes les heures",
    "until": "jusqu'au {date}",

    "new_intro": ("🆕 <b>Nouveau rappel</b> pour tout le foyer\n\n"
                  "Que faut-il faire ?\n"
                  "<i>ex : Sortir la poubelle jaune, Vider le frigo des vieux restes…</i>\n\n"
                  "/cancel pour annuler"),
    "ask_freq": "🔁 À quelle fréquence ?",
    "freq_1": "Tous les jours",
    "freq_7": "Chaque semaine",
    "freq_14": "Toutes les 2 semaines",
    "freq_month": "Chaque mois",
    "freq_n": "Tous les N jours…",
    "ask_monthday": "📆 Quel jour du mois ? (1 à 31)",
    "ask_ndays": "Tous les combien de jours ? (ex : 3)",
    "ask_weekday": "📆 Quel jour de la semaine ?",
    "ask_next": "📆 La prochaine fois, c'est :",
    "ask_hour": "⏰ À quelle heure envoyer le rappel ?",
    "ask_nag": "🔁 Si personne ne répond :",
    "nag_day_btn": "📅 Relancer chaque jour jusqu'à ce que ce soit fait",
    "nag_hour_btn": "⚡ Relancer toutes les heures, le jour même",
    "ask_count": "🔢 Combien de fois ? Envoie un nombre (ex. 4), ou :",
    "count_forever_btn": "♾️ Sans fin",
    "reminder_last": "🏁 Dernière fois",
    "finished": "\n🏁 C'était la dernière fois, le rappel est retiré.",
    "task_created": "✅ Rappel créé pour tout le foyer :\n{summary}\n📅 Premier rappel : {date}\n\n/reminders pour voir la liste.",
    "member_added": "🆕 <b>{who}</b> a ajouté un rappel :\n{summary}",

    "stats_title": "📊 <b>Stats · {name}</b>",
    "stats_30": "30 derniers jours",
    "stats_365": "12 derniers mois",
    "stats_by_task": "<b>Par rappel</b>",
    "stats_task_line": "• {name} : {people}",
    "stats_empty": "Rien de fait pour l'instant. Chaque ✅ compte à partir de maintenant.",
},
}

COMMANDS = ["reminders", "new", "stats", "create", "join", "leave", "language", "help", "cancel"]
LANGUAGE_PROMPT = "🌍 Choose your language · Choisissez votre langue"


class T:
    """Translator for one language: t("key", **values), t.date(d), t.hour(h)."""
    def __init__(self, lang: str):
        self.lang = lang if lang in TEXTS else DEFAULT_LANG
        self.s    = TEXTS[self.lang]

    def __call__(self, key: str, **values) -> str:
        return self.s[key].format(**values)

    def date(self, d: date) -> str:
        return f"{self.s['days'][d.weekday()]} {d.strftime('%d/%m')}"

    def hour(self, hr: int) -> str:
        return self.s["hour"].format(h=hr)


# ── Storage ────────────────────────────────────────────────────────────────────
# Handlers always do load_state() → modify → save_state() with no `await` in
# between, so concurrent handlers and the reminder job never overwrite each other.

def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, IOError) as e:
        logger.error(f"Could not read {path}: {e}")
        return default


def save_json(path: Path, data):
    """Write through a temp file so a crash never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        tmp.replace(path)
    except IOError as e:
        logger.error(f"Could not save {path}: {e}")
        tmp.unlink(missing_ok=True)


def load_state() -> dict:
    return load_json(STATE_FILE, {})

def save_state(state: dict):
    save_json(STATE_FILE, state)


def user_group(state: dict, user_id: str) -> str | None:
    """Code of the household the user belongs to, or None."""
    return next((code for code, g in state.items() if user_id in g.get("users", {})), None)


def random_code(existing, alphabet: str, length: int) -> str:
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(length))
        if code not in existing:
            return code


def set_lang(user_id: str, lang: str):
    prefs = load_json(PREFS_FILE, {})
    prefs[user_id] = lang
    save_json(PREFS_FILE, prefs)


def user_t(update) -> T:
    """Translator for the person who sent `update`. The first time, their language
    is guessed from their Telegram app and remembered."""
    user  = update.effective_user
    prefs = load_json(PREFS_FILE, {})
    lang  = prefs.get(str(user.id))
    if not lang:
        lang = "fr" if (user.language_code or "").startswith("fr") else DEFAULT_LANG
        set_lang(str(user.id), lang)
    return T(lang)


# ── Small helpers ──────────────────────────────────────────────────────────────

def today() -> date:
    return datetime.now(TZ).date()


def first_name(update, t: T) -> str:
    return update.effective_user.first_name or t("someone")


async def notify(ctx, user_ids, render, exclude: str | None = None):
    """Message each user in their own language. render(t) returns a text or (text, keyboard)."""
    prefs = load_json(PREFS_FILE, {})
    for uid in user_ids:
        if uid == exclude:
            continue
        out = render(T(prefs.get(uid, DEFAULT_LANG)))
        text, keyboard = out if isinstance(out, tuple) else (out, None)
        try:
            await ctx.bot.send_message(chat_id=int(uid), text=text, parse_mode=HTML, reply_markup=keyboard)
        except Exception as e:
            logger.warning(f"Could not message {uid}: {e}")


async def safe_edit(query, text: str, reply_markup=None):
    """Edit a callback's message, ignoring 'message is not modified' errors."""
    try:
        await query.edit_message_text(text, parse_mode=HTML, reply_markup=reply_markup)
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            raise


def hour_keyboard(t: T) -> Kb:
    return Kb([[Btn(t.hour(hr), callback_data=f"th_{hr}") for hr in range(start, start + 4)]
               for start in range(6, 24, 4)])


def bot_commands(t: T) -> list:
    return [BotCommand(c, t(f"cmd_{c}")) for c in COMMANDS]


# ── Tasks: recurrence ──────────────────────────────────────────────────────────
#
# A task (state[code]["tasks"][task_id]):
#   name           what to do
#   hour           reminder hour (0-23)
#   anchor         ISO date of the first occurrence
#   every_days     N → every N days from anchor (1 = daily, 7 = weekly...)
#   month_day      D → on day D of each month (clamped to the month's length)
#   nag            "day" (default) or "hour", see module docstring
#   until          optional ISO date of the last occurrence (set from "how many times?")
#   last_handled   ISO date of the latest occurrence marked done/skipped
#   last_reminded  dedup key of the last reminder sent ("YYYY-MM-DD" or "YYYY-MM-DDTHH")

def _month_date(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def task_last(task: dict, day: date) -> date | None:
    """Latest occurrence on or before `day`, or None if the task hasn't started."""
    anchor = date.fromisoformat(task["anchor"])
    if task.get("until"):
        day = min(day, date.fromisoformat(task["until"]))
    if day < anchor:
        return None
    if "month_day" in task:
        d = _month_date(day.year, day.month, task["month_day"])
        if d > day:
            prev = day.replace(day=1) - timedelta(days=1)
            d = _month_date(prev.year, prev.month, task["month_day"])
        return d if d >= anchor else None
    return day - timedelta(days=(day - anchor).days % task["every_days"])


def task_next(task: dict, day: date) -> date | None:
    """First occurrence strictly after `day`, or None if the task is over."""
    d = _next_occurrence(task, day)
    return None if task.get("until") and d.isoformat() > task["until"] else d


def _next_occurrence(task: dict, day: date) -> date:
    anchor = date.fromisoformat(task["anchor"])
    if day < anchor:
        return anchor
    if "month_day" in task:
        d = _month_date(day.year, day.month, task["month_day"])
        if d <= day:
            nxt = day.replace(day=28) + timedelta(days=4)   # some day next month
            d = _month_date(nxt.year, nxt.month, task["month_day"])
        return d
    n = task["every_days"]
    return day + timedelta(days=n - (day - anchor).days % n)


def nth_occurrence(task: dict, count: int) -> date:
    d = date.fromisoformat(task["anchor"])
    for _ in range(count - 1):
        d = _next_occurrence(task, d)
    return d


def is_handled(task: dict, occ: date) -> bool:
    return (task.get("last_handled") or "") >= occ.isoformat()


def task_pending(task: dict, day: date) -> date | None:
    """The occurrence waiting for an answer on `day`, if any.
    Hourly tasks only matter on the day itself."""
    occ = task_last(task, day)
    if not occ or is_handled(task, occ):
        return None
    if task.get("nag") == "hour" and occ != day:
        return None
    return occ


def task_upcoming(task: dict, day: date) -> date | None:
    """Next occurrence after `day` that hasn't already been done in advance."""
    d = task_next(task, day)
    while d and is_handled(task, d):
        d = task_next(task, d)
    return d


def task_finished(task: dict, day: date) -> bool:
    """Nothing left to remind (only possible with `until`)."""
    return not task_pending(task, day) and not task_upcoming(task, day)


def drop_finished(state: dict, day: date) -> bool:
    """Remove finished tasks (mutates `state`). Returns True if any was removed."""
    removed = False
    for group in state.values():
        tasks = group.get("tasks", {})
        for tid in [tid for tid, task in tasks.items() if task_finished(task, day)]:
            del tasks[tid]
            removed = True
    return removed


def describe_recurrence(task: dict, t: T) -> str:
    if "month_day" in task:
        freq = t("every_month", d=task["month_day"])
    else:
        n  = task["every_days"]
        wd = t.s["days"][date.fromisoformat(task["anchor"]).weekday()]
        freq = (t("every_day") if n == 1 else
                t("every_week", wd=wd) if n == 7 else
                t("every_2_weeks", wd=wd) if n == 14 else
                t("every_n_weeks", wd=wd, n=n // 7) if n % 7 == 0 else
                t("every_n_days", n=n))
    nag  = t("nag_hour") if task.get("nag") == "hour" else t("nag_day")
    text = t("recurrence", freq=freq, hour=t.hour(task["hour"]), nag=nag)
    if task.get("until"):
        text += " · " + t("until", date=t.date(date.fromisoformat(task["until"])))
    return text


def describe_when(task: dict, day: date, t: T) -> str:
    pending = task_pending(task, day)
    if pending and pending < day:
        return t("when_waiting", date=t.date(pending))
    if pending:
        return t("when_today", hour=t.hour(task["hour"]))
    return t("when_next", date=t.date(task_upcoming(task, day)))


def tasks_due_now(state: dict, now: datetime) -> list:
    """Find reminders to send now and mark them as sent (mutates `state`).
    Returns a list of (user_ids, code, task_id, task, occurrence)."""
    day, out = now.date(), []
    for code, group in state.items():
        users = list(group.get("users", {}))
        if not users:
            continue
        for tid, task in group.get("tasks", {}).items():
            occ = task_pending(task, day)
            if not occ or now.hour < task["hour"]:
                continue
            key = f"{day.isoformat()}T{now.hour:02d}" if task.get("nag") == "hour" else day.isoformat()
            if task.get("last_reminded") == key:
                continue
            task["last_reminded"] = key
            out.append((users, code, tid, task, occ))
    return out


def reminder_message(t: T, code: str, tid: str, task: dict, occ: date) -> tuple:
    text = f"🔔 <b>{h(task['name'])}</b>"
    if occ.isoformat() == task.get("until"):
        text += "\n" + t("reminder_last")
    if occ < today():
        text += "\n\n" + t("reminder_late", date=t.date(occ))
    stamp = occ.strftime("%Y%m%d")
    return text, Kb([[Btn(t("btn_done"), callback_data=f"tdone:{code}:{tid}:{stamp}"),
                      Btn(t("btn_skip"), callback_data=f"tskip:{code}:{tid}:{stamp}")]])


# ── Migration from the bin-only version ────────────────────────────────────────
# Old groups have no "name": their bin schedule (schedules.json for built-in codes,
# custom_schedules.json for /newschedule ones) becomes ordinary tasks, reminded the
# evening before at 19h then every hour, like before. Old members were French
# speakers. Runs once, at startup. Old keys and files are left untouched.

LEGACY_SCHEDULE_FILES = [Path(os.getenv("SCHEDULES_FILE", "/app/schedules.json")),
                         DATA_DIR / "custom_schedules.json"]
LEGACY_EVE_HOUR = 19


def migrate(state: dict, now: datetime) -> bool:
    legacy = {}
    for path in LEGACY_SCHEDULE_FILES:
        legacy.update(load_json(path, {}))

    if not PREFS_FILE.exists():   # before languages existed, everyone used French
        save_json(PREFS_FILE, {uid: "fr" for g in state.values() for uid in g.get("users", {})})

    day, changed = now.date(), False
    for code, group in state.items():
        if "name" in group:
            continue
        schedule = legacy.get(code, {})
        group["name"] = schedule.get("name", code)
        tasks     = group.setdefault("tasks", {})
        answered  = set(group.get("done_dates", []) + group.get("skip_dates", []))
        deadline  = schedule.get("collection_deadline_hour")

        for c in schedule.get("collections", []):
            if c.get("every_two_weeks") and c.get("reference_date"):
                every  = 14
                anchor = date.fromisoformat(c["reference_date"]) - timedelta(days=1)
            else:
                every  = 7
                anchor = day - timedelta(days=(day.weekday() - (c["weekday"] - 1)) % 7)
            task = {
                "name": f"Sortir la poubelle : {c['label']}"
                        + (f" (ramassage le lendemain avant {deadline}h)" if deadline else ""),
                "every_days": every, "anchor": anchor.isoformat(),
                "hour": LEGACY_EVE_HOUR, "nag": "hour", "created_by": "migration",
            }
            if task_last(task, day) == day and day.isoformat() in answered:
                task["last_handled"] = day.isoformat()   # already answered this evening
            tasks[random_code(tasks, string.ascii_lowercase + string.digits, 5)] = task

        logger.info(f"Migrated group {code} ({group['name']}): {len(schedule.get('collections', []))} bin task(s)")
        changed = True
    return changed


# ── Start, language, help ──────────────────────────────────────────────────────

BOT_USERNAME = ""   # filled at startup, used for invite links


def invite_link(code: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start={code}"


async def on_startup(app):
    global BOT_USERNAME
    BOT_USERNAME = app.bot.username
    # Menu shown according to the Telegram app's language; a person who picks a
    # language with /language gets their own menu (see language_button).
    await app.bot.set_my_commands(bot_commands(T(DEFAULT_LANG)))
    for lang in TEXTS:
        await app.bot.set_my_commands(bot_commands(T(lang)), language_code=lang)


def language_keyboard(code: str = "") -> Kb:
    return Kb([[Btn(label, callback_data=f"lang:{lang}:{code}") for lang, label in LANGS.items()]])


async def start_command(update, ctx):
    """/start, or /start <code> when opened from an invite link.
    The very first time, ask for the language."""
    code = ctx.args[0] if ctx.args else ""
    if str(update.effective_user.id) not in load_json(PREFS_FILE, {}):
        await update.message.reply_text(LANGUAGE_PROMPT, reply_markup=language_keyboard(code))
        return END
    if code:
        return await join_begin(update, ctx, code)
    await send_home(update.message, update, user_t(update))
    return END


async def language_command(update, ctx):
    await update.message.reply_text(LANGUAGE_PROMPT, reply_markup=language_keyboard())


async def language_button(update, ctx):
    """lang:<lang>:<invite code or empty>"""
    query = update.callback_query
    await query.answer()
    _, lang, code = query.data.split(":", 2)
    set_lang(str(update.effective_user.id), lang)
    t = T(lang)
    await safe_edit(query, t("language_set"))
    try:
        await ctx.bot.set_my_commands(bot_commands(t), scope=BotCommandScopeChat(query.message.chat_id))
    except Exception as e:
        logger.warning(f"Could not set commands: {e}")

    if code:   # came from an invite link: carry on joining
        return await join_begin(update, ctx, code)
    await send_home(query.message, update, t)
    return END


async def send_home(message, update, t: T):
    """Help for members, welcome for newcomers."""
    in_group = user_group(load_state(), str(update.effective_user.id))
    await message.reply_text(t("help") if in_group else t("welcome"), parse_mode=HTML)


async def help_command(update, ctx):
    await update.message.reply_text(user_t(update)("help"), parse_mode=HTML)


async def cancel_command(update, ctx):
    for key in ("tw", "join"):
        ctx.user_data.pop(key, None)
    await update.message.reply_text(user_t(update)("cancelled"))
    return END


async def stale_button(update, ctx):
    """Any button nobody handles any more (old message, finished conversation)."""
    await update.callback_query.answer(user_t(update)("stale_button"), show_alert=True)


# ── Household: create, join, leave ─────────────────────────────────────────────

async def create_start(update, ctx):
    t     = user_t(update)
    state = load_state()
    code  = user_group(state, str(update.effective_user.id))
    if code:
        await update.message.reply_text(t("already_in", name=h(state[code]["name"])), parse_mode=HTML)
        return END
    await update.message.reply_text(t("create_ask_name"))
    return F_NAME


async def create_name(update, ctx):
    t    = user_t(update)
    name = update.message.text.strip()[:100]
    if not name:
        await update.message.reply_text(t("empty_retry"))
        return F_NAME

    state   = load_state()
    user_id = str(update.effective_user.id)
    if user_group(state, user_id):
        await update.message.reply_text(t("join_failed"))
        return END
    code = random_code(state, string.ascii_uppercase + string.digits, 6)
    state[code] = {"name": name, "users": {user_id: first_name(update, t)}, "tasks": {}}
    save_state(state)

    await update.message.reply_text(t("created", name=h(name), link=invite_link(code)), parse_mode=HTML)
    return END


async def join_command(update, ctx):
    if not ctx.args:
        await update.message.reply_text(user_t(update)("join_usage"))
        return END
    return await join_begin(update, ctx, ctx.args[0])


async def join_begin(update, ctx, wanted: str):
    t       = user_t(update)
    message = update.effective_message
    state   = load_state()
    code    = next((c for c in state if c.upper() == wanted.strip().upper()), None)
    current = user_group(state, str(update.effective_user.id))
    if not code:
        await message.reply_text(t("code_not_found", code=h(wanted)), parse_mode=HTML)
        return END
    if current == code:
        await message.reply_text(t("already_in_this"))
        return END
    if current:
        await message.reply_text(t("already_in", name=h(state[current]["name"])), parse_mode=HTML)
        return END

    ctx.user_data["join"] = code
    await message.reply_text(t("join_ask_name", name=h(state[code]["name"])), parse_mode=HTML)
    return J_NAME


async def join_name(update, ctx):
    t    = user_t(update)
    name = update.message.text.strip()[:64]
    if not name:
        await update.message.reply_text(t("empty_retry"))
        return J_NAME

    state   = load_state()
    user_id = str(update.effective_user.id)
    group   = state.get(ctx.user_data.pop("join", None))
    if not group or user_group(state, user_id):
        await update.message.reply_text(t("join_failed"))
        return END
    group.setdefault("users", {})[user_id] = name
    save_state(state)

    await update.message.reply_text(t("joined", name=h(group["name"]), who=h(name)), parse_mode=HTML)
    await notify(ctx, group["users"], lambda t: t("member_joined", who=h(name)), exclude=user_id)
    return END


async def leave_command(update, ctx):
    t     = user_t(update)
    state = load_state()
    code  = user_group(state, str(update.effective_user.id))
    if not code:
        await update.message.reply_text(t("no_group"))
        return
    await update.message.reply_text(
        t("leave_confirm", name=h(state[code]["name"])), parse_mode=HTML,
        reply_markup=Kb([[Btn(t("btn_leave"), callback_data="quit:yes"),
                          Btn(t("btn_no"),    callback_data="quit:no")]]))


async def leave_button(update, ctx):
    t     = user_t(update)
    query = update.callback_query
    await query.answer()
    if query.data != "quit:yes":
        await safe_edit(query, t("stay"))
        return

    state   = load_state()
    user_id = str(update.effective_user.id)
    code    = user_group(state, user_id)
    if not code:
        await safe_edit(query, t("no_group"))
        return
    name = state[code]["users"].pop(user_id)
    save_state(state)
    await safe_edit(query, t("left"))
    await notify(ctx, state[code]["users"], lambda t: t("member_left", who=h(name)))


# ── Task list & buttons ────────────────────────────────────────────────────────

def render_tasks(state: dict, code: str, t: T) -> tuple:
    """Text + keyboard of the /reminders screen."""
    group = state[code]
    tasks = group.get("tasks", {})
    day   = today()

    lines = [
        f"🏠 <b>{h(group['name'])}</b>",
        f"👥 {', '.join(h(n) for n in group.get('users', {}).values())}",
        t("list_invite", link=invite_link(code)),
    ]
    if not tasks:
        lines.append("\n" + t("list_empty"))

    rows    = []
    ordered = sorted(tasks.items(), key=lambda kv: task_pending(kv[1], day) or task_upcoming(kv[1], day))
    for i, (tid, task) in enumerate(ordered, 1):
        lines.append(f"\n<b>{i}. {h(task['name'])}</b>\n"
                     f"   🔁 {describe_recurrence(task, t)}\n"
                     f"   {describe_when(task, day, t)}")
        short = task["name"] if len(task["name"]) <= 24 else task["name"][:23] + "…"
        rows.append([Btn(f"✅ {i}. {short}", callback_data=f"tdone:{code}:{tid}"),
                     Btn(f"🗑️ {i}",           callback_data=f"tdel:{code}:{tid}")])

    if tasks:
        lines.append("\n" + t("list_footer"))
    rows.append([Btn(t("btn_new"), callback_data="tnew")])
    return "\n".join(lines), Kb(rows)


async def tasks_command(update, ctx):
    t     = user_t(update)
    state = load_state()
    if drop_finished(state, today()):
        save_state(state)
    code  = user_group(state, str(update.effective_user.id))
    if not code:
        await update.message.reply_text(t("no_group"))
        return
    text, keyboard = render_tasks(state, code, t)
    await update.message.reply_text(text, parse_mode=HTML, reply_markup=keyboard)


async def task_button(update, ctx):
    """Callbacks:
      tdone:<code>:<tid>[:<YYYYMMDD>]   done (with date → from a reminder, else from the list)
      tskip:<code>:<tid>:<YYYYMMDD>     skip this occurrence (from a reminder)
      tdel:<code>:<tid>                 ask to delete
      tdelok:<code>:<tid>               delete
      tlist:<code>                      back to the list
    """
    t       = user_t(update)
    query   = update.callback_query
    parts   = query.data.split(":")
    action, code = parts[0], parts[1]
    user_id = str(update.effective_user.id)

    state = load_state()
    if drop_finished(state, today()):
        save_state(state)
    group = state.get(code)
    if not group or user_id not in group.get("users", {}):
        await query.answer(t("not_member"), show_alert=True)
        return
    who = h(group["users"][user_id] or first_name(update, t))

    if action == "tlist":
        await query.answer()
        await safe_edit(query, *render_tasks(state, code, t))
        return

    tid  = parts[2]
    task = group.get("tasks", {}).get(tid)
    if not task:
        await query.answer(t("task_gone"), show_alert=True)
        await safe_edit(query, *render_tasks(state, code, t))
        return
    name = h(task["name"])

    if action == "tdel":
        await query.answer()
        await safe_edit(query, t("delete_confirm", name=name),
                        Kb([[Btn(t("btn_delete"), callback_data=f"tdelok:{code}:{tid}"),
                             Btn(t("btn_no"),     callback_data=f"tlist:{code}")]]))
        return

    if action == "tdelok":
        del group["tasks"][tid]
        save_state(state)
        await query.answer(t("deleted"))
        await safe_edit(query, *render_tasks(state, code, t))
        await notify(ctx, group["users"], lambda t: t("member_deleted", who=who, name=name), exclude=user_id)
        return

    # tdone / tskip
    from_reminder = len(parts) > 3
    if from_reminder:
        occ = datetime.strptime(parts[3], "%Y%m%d").date()
    else:
        occ = task_pending(task, today()) or task_next(task, today())

    if is_handled(task, occ):
        await query.answer(t("already_done"))
        if from_reminder:
            await safe_edit(query, t("already_done_msg", name=name))
        else:
            await safe_edit(query, *render_tasks(state, code, t))
        return

    skip = action == "tskip"
    task["last_handled"] = occ.isoformat()
    if not skip:   # skipping wasn't needed: it doesn't count
        log_done(group, task["name"], user_id)
    over = drop_finished(state, today())   # that was the last occurrence
    save_state(state)
    await query.answer()

    def end(t):
        return t("finished") if over else ""
    if from_reminder:
        await safe_edit(query, t("skipped_by" if skip else "done_by", name=name, who=who) + end(t))
    else:
        await safe_edit(query, *render_tasks(state, code, t))
    await notify(ctx, group["users"],
                 lambda t: t("member_skipped" if skip else "member_done", who=who, name=name,
                             early="" if occ <= today() else t("early", date=t.date(occ))) + end(t),
                 exclude=user_id)


# ── Stats ──────────────────────────────────────────────────────────────────────
# group["history"]: [{"day": "YYYY-MM-DD", "task": "<name>", "by": "<user_id>"}], one per ✅

def log_done(group: dict, task_name: str, user_id: str):
    day    = today()
    cutoff = (day - timedelta(days=HISTORY_DAYS)).isoformat()
    group["history"] = [e for e in group.get("history", []) if e["day"] > cutoff]
    group["history"].append({"day": day.isoformat(), "task": task_name, "by": user_id})


def render_stats(group: dict, days: int, t: T) -> tuple:
    """Text + keyboard of the /stats screen: current members, over the last `days` days."""
    users  = group.get("users", {})
    since  = (today() - timedelta(days=days)).isoformat()
    recent = [e for e in group.get("history", [])
              if e["day"] > since and e["by"] in users and e.get("done", True)]   # ⏭️ logged by an early version
    lines  = [t("stats_title", name=h(group["name"])), f"<i>{t(f'stats_{days}')}</i>", ""]

    if not recent:
        lines.append(t("stats_empty"))
    else:
        done   = Counter(e["by"] for e in recent)
        levels = sorted(set(done.values()), reverse=True)   # ties share a medal
        for uid in sorted(users, key=lambda u: (-done[u], users[u].lower())):
            rank  = levels.index(done[uid]) if done[uid] else 99
            medal = ("🥇", "🥈", "🥉")[rank] if rank < 3 else "▫️"
            lines.append(f"{medal} {h(users[uid])} — {done[uid]} ✅")

        per_task = {}
        for e in recent:
            per_task.setdefault(e["task"], Counter())[e["by"]] += 1
        lines += ["", t("stats_by_task")]
        for name, who in sorted(per_task.items(), key=lambda kv: -kv[1].total())[:15]:
            people = ", ".join(f"{h(users[u])} {n}" for u, n in who.most_common())
            lines.append(t("stats_task_line", name=h(name), people=people))

    keyboard = Kb([[Btn(("• " if d == days else "") + t(f"stats_{d}"), callback_data=f"stats:{d}")
                    for d in STATS_PERIODS]])
    return "\n".join(lines), keyboard


async def stats_command(update, ctx):
    t     = user_t(update)
    state = load_state()
    code  = user_group(state, str(update.effective_user.id))
    if not code:
        await update.message.reply_text(t("no_group"))
        return
    text, keyboard = render_stats(state[code], STATS_PERIODS[0], t)
    await update.message.reply_text(text, parse_mode=HTML, reply_markup=keyboard)


async def stats_button(update, ctx):
    """Callback stats:<days>: switch period."""
    t     = user_t(update)
    query = update.callback_query
    state = load_state()
    code  = user_group(state, str(update.effective_user.id))
    if not code:
        await query.answer(t("not_member"), show_alert=True)
        return
    await query.answer()
    await safe_edit(query, *render_stats(state[code], int(query.data.split(":")[1]), t))


# ── New task flow ──────────────────────────────────────────────────────────────
# ctx.user_data["tw"] holds the task being built: code, name, every_days | month_day, first, hour, nag

async def task_new_start(update, ctx):
    t = user_t(update)
    if update.callback_query:
        await update.callback_query.answer()
    message = update.effective_message

    code = user_group(load_state(), str(update.effective_user.id))
    if not code:
        await message.reply_text(t("no_group"))
        return END

    ctx.user_data["tw"] = {"code": code}
    await message.reply_text(t("new_intro"), parse_mode=HTML)
    return T_NAME


async def task_new_name(update, ctx):
    t    = user_t(update)
    text = update.message.text.strip()
    if not text:
        await update.message.reply_text(t("empty_retry"))
        return T_NAME

    ctx.user_data["tw"]["name"] = text[:200]
    await update.message.reply_text(t("ask_freq"), reply_markup=Kb(
        [[Btn(t(f"freq_{f}"), callback_data=f"tf_{f}")] for f in ("1", "7", "14", "month", "n")]))
    return T_FREQ


async def task_new_freq(update, ctx):
    t     = user_t(update)
    query = update.callback_query
    await query.answer()
    choice = query.data[3:]
    tw = ctx.user_data["tw"]

    if choice == "month":
        await query.message.reply_text(t("ask_monthday"))
        return T_MONTHDAY
    if choice == "n":
        await query.message.reply_text(t("ask_ndays"))
        return T_NDAYS

    tw["every_days"] = int(choice)
    if tw["every_days"] == 1:
        tw["first"] = today().isoformat()
        return await _ask_hour(query.message, t)

    await query.message.reply_text(t("ask_weekday"), reply_markup=Kb([[
        Btn(t.s["days_short"][i], callback_data=f"twd_{i}") for i in range(7)]]))
    return T_WEEKDAY


async def task_new_weekday(update, ctx):
    t     = user_t(update)
    query = update.callback_query
    await query.answer()
    weekday = int(query.data[4:])
    day   = today()
    first = day + timedelta(days=(weekday - day.weekday()) % 7)
    tw    = ctx.user_data["tw"]
    tw["first"] = first.isoformat()

    if tw["every_days"] == 14:   # which of the two weeks?
        options = [first, first + timedelta(days=7)]
        await query.message.reply_text(t("ask_next"), reply_markup=Kb([[
            Btn(t.date(d), callback_data=f"tst_{d.strftime('%Y%m%d')}") for d in options]]))
        return T_START
    return await _ask_hour(query.message, t)


async def task_new_start_date(update, ctx):
    t     = user_t(update)
    query = update.callback_query
    await query.answer()
    ctx.user_data["tw"]["first"] = datetime.strptime(query.data[4:], "%Y%m%d").date().isoformat()
    return await _ask_hour(query.message, t)


async def task_new_ndays(update, ctx):
    t = user_t(update)
    try:
        n = int(update.message.text.strip())
        assert 1 <= n <= 365
    except (ValueError, AssertionError):
        await update.message.reply_text(t("number_between", min=1, max=365))
        return T_NDAYS
    ctx.user_data["tw"].update(every_days=n, first=today().isoformat())
    return await _ask_hour(update.message, t)


async def task_new_monthday(update, ctx):
    t = user_t(update)
    try:
        d = int(update.message.text.strip())
        assert 1 <= d <= 31
    except (ValueError, AssertionError):
        await update.message.reply_text(t("number_between", min=1, max=31))
        return T_MONTHDAY

    day   = today()
    first = _month_date(day.year, day.month, d)
    if first < day:
        nxt   = day.replace(day=28) + timedelta(days=4)
        first = _month_date(nxt.year, nxt.month, d)
    ctx.user_data["tw"].update(month_day=d, first=first.isoformat())
    return await _ask_hour(update.message, t)


async def _ask_hour(message, t: T):
    await message.reply_text(t("ask_hour"), reply_markup=hour_keyboard(t))
    return T_HOUR


async def task_new_hour(update, ctx):
    t     = user_t(update)
    query = update.callback_query
    await query.answer()
    ctx.user_data["tw"]["hour"] = int(query.data[3:])
    await query.message.reply_text(t("ask_nag"), reply_markup=Kb([
        [Btn(t("nag_day_btn"),  callback_data="tng_day")],
        [Btn(t("nag_hour_btn"), callback_data="tng_hour")],
    ]))
    return T_NAG


async def task_new_nag(update, ctx):
    t     = user_t(update)
    query = update.callback_query
    await query.answer()
    ctx.user_data["tw"]["nag"] = query.data[4:]
    await query.message.reply_text(t("ask_count"), reply_markup=Kb([
        [Btn(t("count_forever_btn"), callback_data="tcn_inf")]]))
    return T_COUNT


async def task_new_count(update, ctx):
    t = user_t(update)
    if update.callback_query:   # ♾️ no end
        await update.callback_query.answer()
        count = None
    else:
        try:
            count = int(update.message.text.strip())
            assert 1 <= count <= 999
        except (ValueError, AssertionError):
            await update.message.reply_text(t("number_between", min=1, max=999))
            return T_COUNT
    message = update.effective_message
    tw  = ctx.user_data.pop("tw", {})
    now = datetime.now(TZ)

    task = {"name": tw["name"], "hour": tw["hour"], "anchor": tw["first"], "nag": tw["nag"],
            "created_by": first_name(update, t)}
    if "month_day" in tw:
        task["month_day"] = tw["month_day"]
    else:
        task["every_days"] = tw["every_days"]

    # First occurrence is today but the hour has passed → start at the next one
    if task["anchor"] == now.date().isoformat() and now.hour >= task["hour"]:
        task["anchor"] = task_next(task, now.date()).isoformat()
    if count:
        task["until"] = nth_occurrence(task, count).isoformat()

    state   = load_state()
    user_id = str(update.effective_user.id)
    group   = state.get(tw.get("code"))
    if not group or user_id not in group.get("users", {}):
        await message.reply_text(t("not_member"))
        return END

    tasks = group.setdefault("tasks", {})
    tasks[random_code(tasks, string.ascii_lowercase + string.digits, 5)] = task
    save_state(state)

    def summary(t):
        return f"<b>{h(task['name'])}</b>\n🔁 {describe_recurrence(task, t)}"
    first = date.fromisoformat(task["anchor"])
    who   = h(group["users"][user_id])
    await message.reply_text(t("task_created", summary=summary(t), date=t.date(first)), parse_mode=HTML)
    await notify(ctx, group["users"], lambda t: t("member_added", who=who, summary=summary(t)), exclude=user_id)
    return END


# ── Reminder job ───────────────────────────────────────────────────────────────

async def reminder_job(ctx):
    state   = load_state()
    now     = datetime.now(TZ)
    removed = drop_finished(state, now.date())
    due     = tasks_due_now(state, now)
    if not due and not removed:
        return
    save_state(state)   # mark as sent before any `await`
    for users, code, tid, task, occ in due:
        await notify(ctx, users, lambda t: reminder_message(t, code, tid, task, occ))


async def error_handler(update, ctx):
    logger.error("Unhandled error", exc_info=ctx.error)


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_TOKEN environment variable not set.")

    state = load_state()
    if migrate(state, datetime.now(TZ)):
        save_state(state)

    app  = Application.builder().token(token).post_init(on_startup).build()
    text = filters.TEXT & ~filters.COMMAND
    # Conversations: a command restarts them, and they expire if abandoned, so a
    # forgotten question never swallows a message typed days later.
    conv = dict(fallbacks=[CommandHandler("cancel", cancel_command)],
                allow_reentry=True, conversation_timeout=CONV_TIMEOUT)

    app.add_handlers([
        CommandHandler("help",      help_command),
        CommandHandler("reminders", tasks_command),
        CommandHandler("stats",     stats_command),
        CommandHandler("leave",     leave_command),
        CommandHandler("language",  language_command),

        ConversationHandler(
            entry_points=[CommandHandler("new", task_new_start),
                          CallbackQueryHandler(task_new_start, pattern="^tnew$")],
            states={
                T_NAME:     [MessageHandler(text, task_new_name)],
                T_FREQ:     [CallbackQueryHandler(task_new_freq,       pattern=r"^tf_(\d+|month|n)$")],
                T_WEEKDAY:  [CallbackQueryHandler(task_new_weekday,    pattern=r"^twd_\d$")],
                T_START:    [CallbackQueryHandler(task_new_start_date, pattern=r"^tst_\d{8}$")],
                T_NDAYS:    [MessageHandler(text, task_new_ndays)],
                T_MONTHDAY: [MessageHandler(text, task_new_monthday)],
                T_HOUR:     [CallbackQueryHandler(task_new_hour,       pattern=r"^th_\d+$")],
                T_NAG:      [CallbackQueryHandler(task_new_nag,        pattern=r"^tng_(day|hour)$")],
                T_COUNT:    [CallbackQueryHandler(task_new_count,      pattern=r"^tcn_inf$"),
                             MessageHandler(text, task_new_count)],
            },
            **conv,
        ),
        ConversationHandler(   # /start (invite link) and the language choice can lead to joining
            entry_points=[CommandHandler("join",  join_command),
                          CommandHandler("start", start_command),
                          CallbackQueryHandler(language_button, pattern=r"^lang:")],
            states={J_NAME: [MessageHandler(text, join_name)]},
            **conv,
        ),
        ConversationHandler(
            entry_points=[CommandHandler("create", create_start)],
            states={F_NAME: [MessageHandler(text, create_name)]},
            **conv,
        ),

        CallbackQueryHandler(task_button,  pattern=r"^t(done|skip|del|delok|list):"),
        CallbackQueryHandler(leave_button, pattern=r"^quit:"),
        CallbackQueryHandler(stats_button, pattern=r"^stats:(30|365)$"),
        CallbackQueryHandler(stale_button),
    ])
    app.add_error_handler(error_handler)
    app.job_queue.run_repeating(reminder_job, interval=JOB_INTERVAL, first=JOB_FIRST)

    logger.info("Bot started.")
    app.run_polling()


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
r"""Telegram progress pings: what is done, what is left, and what kind of jobs are being applied to.

One-step setup (what the AI runs when the user pastes a bot token):
  .venv\Scripts\python.exe src\telegram_status.py --connect --token <token>
  -> checks the token, stores it in the TELEGRAM_BOT_TOKEN *user environment variable* (never a file), waits up to
     5 minutes for the user to press Start in the bot, saves the chat id, installs the 10-minute task and sends a
     first status. Without --token it uses the variable that is already set.

Manual setup:
  1. Store the bot token as a Windows *user environment variable* (never in a file):
       [Environment]::SetEnvironmentVariable("TELEGRAM_BOT_TOKEN", "<token>", "User")
  2. Send any message (e.g. /start) to your bot in Telegram, then run:
       .venv\\Scripts\\python.exe src\\telegram_status.py --setup     # saves your chat id to profile/telegram.json
  3. Schedule it every 10 minutes:
       .venv\\Scripts\\python.exe src\\telegram_status.py --install   # Windows Task Scheduler, runs --once every 10 min

Run by hand:
  --once     send one status message now
  --always   with --once: send even when nothing has changed (default: after 60 idle minutes it sends a single
             "idle" note and then stays quiet until something moves again)
  --test     send a test message
  --uninstall  remove the scheduled task

Reads: jobs/progress.json (sweep), jobs/Job_Leads_<today>.xlsx (rows and statuses), outbox/sent_all.json (sends),
NEEDS_*.md (open items for the user). Sends nothing but counts, companies and role titles.
"""
import os, sys, json, glob, re, datetime, argparse, hashlib, subprocess
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys.stdout is None:  # pythonw.exe (Task Scheduler) has no console: log to a file instead
    os.makedirs(os.path.join(ROOT, "jobs"), exist_ok=True)
    sys.stdout = sys.stderr = open(os.path.join(ROOT, "jobs", "telegram.log"), "a", encoding="utf-8", buffering=1)
    print(f"--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S}")
else:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(ROOT, "scraper"))
sys.path.insert(0, os.path.join(ROOT, "src"))
from safeio import atomic_json, read_json  # noqa: E402
CFG_F = os.path.join(ROOT, "profile", "telegram.json")
STATE_F = os.path.join(ROOT, "profile", "telegram_state.json")
TASK = "ResumeWorkstation Telegram Status"
IDLE_MIN = 60
API = "https://api.telegram.org/bot{}/{}"


# ---------------------------------------------------------------- telegram
def token():
    t = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not t and os.name == "nt":  # a scheduled task may not see a freshly set variable: read the registry
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                t = winreg.QueryValueEx(k, "TELEGRAM_BOT_TOKEN")[0]
        except OSError:
            pass
    if not t:
        sys.exit("TELEGRAM_BOT_TOKEN is not set (user environment variable) - see --help")
    return t.strip()


def call(method, **params):
    import requests
    r = requests.post(API.format(token(), method), json=params, timeout=30)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram {method} failed: {data.get('description')}")
    return data["result"]


def chat_id():
    if not os.path.exists(CFG_F):
        sys.exit("no chat id yet - message the bot, then run --setup")
    return read_json(CFG_F)["chat_id"]


def send(text):
    call("sendMessage", chat_id=chat_id(), text=text, parse_mode="HTML", disable_web_page_preview=True)


# ---------------------------------------------------------------- status
def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def local_dt(iso):
    """Naive local datetime from an ISO string (with or without zone), or None."""
    if not iso:
        return None
    try:
        d = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def tidy(text):
    """Posting titles are full of pipes and repeated spacing: turn them into one readable phrase."""
    t = re.sub(r"\s*\|+\s*", " · ", str(text or ""))
    t = re.sub(r"\s*[–—-]\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip(" ·,|")


def clip(text, n):
    """Truncate on a word boundary, then re-clean the ends, so a cut never leaves a dangling separator."""
    t = tidy(text)
    if len(t) > n:
        t = t[:n].rsplit(" ", 1)[0] if " " in t[:n] else t[:n]
    return re.sub(r"[\s·,|]+$", "", t)


def category(title):
    try:
        import common
        c = common.category_of(title)
    except Exception:
        c = "Other"
    if c == "Other" and re.search(r"pharmac", title or "", re.I):
        c = "Pharmacist"
    return c


def read_excel(today):
    path = os.path.join(ROOT, "jobs", f"Job_Leads_{today}.xlsx")
    if not os.path.exists(path):
        return None
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:  # read-only workbooks keep the file open until closed; Excel and Windows can't write it meanwhile
        ws = None
        for s in wb.worksheets:
            first = next(s.iter_rows(min_row=1, max_row=1, values_only=True), ())
            if {"ID", "Status"} <= {str(h) for h in first if h is not None}:
                ws = s
                break
        ws = ws or wb.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    hdr = [str(h) for h in rows[0]]
    return [dict(zip(hdr, r)) for r in rows[1:] if r and r[0]]


def read_portal(today):
    path = os.path.join(ROOT, "jobs", f"Job_Leads_{today}.xlsx")
    if not os.path.exists(path):
        return []
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if "Apply on site" not in wb.sheetnames:
            return []
        rows = list(wb["Apply on site"].iter_rows(values_only=True))
    finally:
        wb.close()
    if not rows:
        return []
    hdr = [str(h) for h in rows[0]]
    return [dict(zip(hdr, r)) for r in rows[1:] if r and any(r)]


def build_status():
    """One short message: header, sweep, pipeline, what is next, what was last sent, anything wrong.

    Design rules (26 Nov 2026, owner: the old message was cluttered):
    - at most 6 lines, one idea per line, never the same count twice;
    - no job-type or fit histograms, no WhatsApp figures while WhatsApp sending is off;
    - a failure is only reported for the channel actually in use (email), and only as one short line;
    - roles the owner ruled out (MR / business development / sales) are counted as off-role, not as work left.
    """
    now = datetime.datetime.now()
    today = now.date().isoformat()
    BL = chr(10) + "⏭ "   # a new line that starts with the same marker
    lines = [f"📋 <b>{now:%d %b, %H:%M}</b>"]
    warn = []

    # --- sweep: one line, and only while it is running or finished today
    pf = os.path.join(ROOT, "jobs", "progress.json")
    try:
        p = read_json(pf, {}) or {}
    except ValueError:  # corrupt file: report it instead of crashing the scheduled task
        p = {"state": "unreadable"}
    if p.get("date") == today and p.get("state") == "running":
        upd = local_dt(p.get("updated"))
        age = (now - upd).total_seconds() / 60 if upd else None
        if age is not None and age > 15:
            warn.append(f"sweep silent for {int(age)} min")
        where = f"{esc(p.get('term', ''))} @ {esc(p.get('location', ''))}" if p.get("term") else ""
        lines.append(f"🔎 {p.get('queries_done', '?')}/{p.get('queries_total', '?')}"
                     + (f" · {where}" if where else "")
                     + f" · <b>+{p.get('leads', 0)}</b> new")
    elif p.get("date") == today and p.get("state") == "finished":
        lines.append(f"🔎 sweep finished · <b>+{p.get('leads', 0)}</b> new")
    elif p.get("state") == "unreadable":
        warn.append("jobs/progress.json is unreadable")
    elif p.get("date") != today:
        warn.append("sweep not run today")

    # --- pipeline: one line
    rows = read_excel(today) or []
    by_id = {str(r.get("ID")): r for r in rows}
    try:
        from rank_leads import _off_target
    except Exception:
        _off_target = lambda role: False
    if rows:
        st = Counter(str(r.get("Status") or "") for r in rows)
        off = [r for r in rows if _off_target(str(r.get("Role / Opening") or "").lower())
               and str(r.get("Status") or "") in ("To Send", "Approved")]
        q = [r for r in rows if str(r.get("Status") or "") in ("To Send", "Approved")
             and not _off_target(str(r.get("Role / Opening") or "").lower())]
        done = sum(v for k, v in st.items() if k in ("Sent", "Followed Up", "Replied", "Interview", "Offer"))
        skipped = sum(v for k, v in st.items() if k.startswith("Skipped") or k in ("Rejected", "Bounced", "Expired"))
        phone_only = sum(1 for r in q if not str(r.get("HR Email") or "").strip())
        line = f"📊 <b>{len(rows)} leads</b> · {done} sent · {len(q)} left"
        if phone_only:
            line += f" ({phone_only} phone-only)"
        if skipped:
            line += f" · {skipped} skipped"
        if off:
            line += f" · {len(off)} off-role"
        lines.append(line)
        good = [f"{st[k]} {k.lower()}" for k in ("Replied", "Interview", "Offer") if st.get(k)]
        if good:
            lines.append("🎉 " + " · ".join(good))
        if q:
            q.sort(key=lambda r: str(r.get("Fit") or "") != "Strong")  # Strong first if the Fit column says so
            lines.append("⏭ " + BL.join(
                f"{esc(clip(r.get('Role / Opening'), 34))} @ {esc(clip(r.get('Company'), 22))}" for r in q[:2]))

    p_rows = read_portal(today)
    if p_rows:
        p_app = sum(1 for r in p_rows if str(r.get("Applied?") or "").strip().lower() in ("yes", "y", "applied"))
        p_skip = sum(1 for r in p_rows if str(r.get("Applied?") or "").strip().lower() in ("skipped", "skip"))
        p_left = len(p_rows) - p_app - p_skip
        pline = f"🌐 <b>Apply on site</b>: {len(p_rows)} · {p_app} applied · {p_left} left"
        if p_skip:
            pline += f" · {p_skip} skipped"
        lines.append(pline)

    # --- what was sent today: one line for the tally, one for the latest
    sf = os.path.join(ROOT, "outbox", "sent_all.json")
    sent = read_json(sf, {}) or {}
    todays = [(k, v, local_dt(v.get("at"))) for k, v in sent.items()]
    todays = sorted([t for t in todays if t[2] and t[2].date() == now.date()], key=lambda t: t[2])
    if todays:
        em = [t for t in todays if not str(t[1].get("to", "")).startswith("whatsapp:")]
        email_ok = sum(1 for _, v, _ in em if v.get("result") == "SENT")
        email_bad = len(em) - email_ok
        if email_bad:
            warn.append(f"{email_bad} email send(s) failed")
        last = em[-1] if em else todays[-1]
        k, v, t = last
        row = by_id.get(k.replace("-WA", ""))
        what = (f"{esc(clip(row.get('Role / Opening'), 34))} @ {esc(clip(row.get('Company'), 22))}"
                if row else esc(str(v.get("to"))[:40]))
        state = {"SENT": "sent", "ERROR": "failed", "NOT_ON_WA": "no WhatsApp"}.get(str(v.get("result")), str(v.get("result")).lower())
        head = "▶ " if (now - t).total_seconds() < 15 * 60 else "🕘"
        lines.append(f"{head} {t:%H:%M} {what} — {state}")

    # --- anything wrong, in one line
    need = 0
    for f in glob.glob(os.path.join(ROOT, "NEEDS_*.md")):
        with open(f, encoding="utf-8") as fh:
            need += sum(1 for l in fh if re.match(r"\s*[-*] \[ \]", l))
    if need:
        lines.append(f"🙋 {need} item(s) waiting on you")
    if warn:
        lines.append("⚠ " + " · ".join(warn))

    fp = hashlib.sha1("\n".join(lines[1:]).encode()).hexdigest()
    return "\n".join(lines), fp


# ---------------------------------------------------------------- commands
def once(always=False):
    text, fp = build_status()
    try:
        st = read_json(STATE_F, {}) or {}
    except ValueError:
        st = {}
    now = datetime.datetime.now()
    changed = local_dt(st.get("changed"))
    if fp != st.get("fp") or changed is None:  # new content, or an empty/old state file without a timestamp
        st.update(fp=fp, changed=now.isoformat(timespec="seconds"), idle_sent=False)
        changed = now
    idle_for = (now - changed).total_seconds() / 60
    if not always and idle_for >= IDLE_MIN:
        if not st.get("idle_sent"):
            send(text + f"\n\n💤 Nothing has moved for {int(idle_for)} min. Pausing pings until something changes.")
            st["idle_sent"] = True
            print("sent idle note")
        else:
            print("idle - skipped")
    else:
        send(text)
        print(text)
    atomic_json(STATE_F, st)


def store_token(t):
    """Persist the token as a Windows user environment variable (registry), passed via env, never via a file."""
    os.environ["TELEGRAM_BOT_TOKEN"] = t
    if os.name == "nt":
        env = dict(os.environ, TG_NEW_TOKEN=t)
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "[Environment]::SetEnvironmentVariable('TELEGRAM_BOT_TOKEN', $env:TG_NEW_TOKEN, 'User')"],
                       check=True, env=env)


def connect(tok=None, wait=300):
    import time
    if tok:
        tok = tok.strip()
        if not re.fullmatch(r"\d{6,12}:[A-Za-z0-9_-]{30,}", tok):
            sys.exit("that does not look like a bot token (expected 123456789:AA...) - copy it again from @BotFather")
        os.environ["TELEGRAM_BOT_TOKEN"] = tok
    me = call("getMe")
    if tok:
        store_token(tok)
    print(f"bot ok: @{me['username']} - " + ("token stored in the TELEGRAM_BOT_TOKEN user environment variable" if tok
                                               else "using the TELEGRAM_BOT_TOKEN already set"))
    print(f"ACTION: open https://t.me/{me['username']} and press Start (waiting up to {wait // 60} min)", flush=True)
    end = time.time() + wait
    while time.time() < end:
        ups = call("getUpdates", timeout=20)
        if any("message" in u for u in ups):
            break
    else:
        sys.exit("no message received - press Start in the bot, then run --connect again")
    setup()
    install()
    once(always=True)


def setup():
    ups = call("getUpdates")
    chats = {u["message"]["chat"]["id"]: u["message"]["chat"] for u in ups if "message" in u}
    if not chats:
        sys.exit("no messages yet - open your bot in Telegram, press Start (or send any message), then run --setup again")
    cid, chat = list(chats.items())[-1]
    os.makedirs(os.path.dirname(CFG_F), exist_ok=True)
    atomic_json(CFG_F, {"chat_id": cid})
    print(f"saved chat id for {chat.get('first_name') or chat.get('title')} -> {CFG_F}")
    send("✅ ResumeWorkstation connected. You'll get progress here every 10 minutes while work is running.")


def install():
    pyw = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    script = os.path.abspath(__file__)
    ps = (f"$a = New-ScheduledTaskAction -Execute '{pyw}' -Argument '\"{script}\" --once' -WorkingDirectory '{ROOT}';"
          f"$t = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10);"
          f"$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries "
          f"-ExecutionTimeLimit (New-TimeSpan -Minutes 5);"
          f"Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Settings $s -Force | Out-Null;"
          f"Get-ScheduledTask -TaskName '{TASK}' | Select-Object TaskName, State | Format-List")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)


def uninstall():
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Unregister-ScheduledTask -TaskName '{TASK}' -Confirm:$false"], check=True)
    print("removed scheduled task", TASK)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    for f in ("connect", "once", "setup", "install", "uninstall", "test", "print"):
        g.add_argument("--" + f, action="store_true")
    ap.add_argument("--always", action="store_true")
    ap.add_argument("--token", help="bot token from @BotFather (with --connect)")
    ap.add_argument("--wait", type=int, default=300, help="seconds --connect waits for you to press Start")
    a = ap.parse_args()
    if a.connect:
        connect(a.token, a.wait)
    elif a.setup:
        setup()
    elif a.install:
        install()
    elif a.uninstall:
        uninstall()
    elif a.test:
        send("🔔 Test from ResumeWorkstation")
        print("sent")
    elif a.print:
        print(build_status()[0])
    else:
        once(a.always)

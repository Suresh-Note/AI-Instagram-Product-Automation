"""Keep the local n8n schedule in sync with the project's saved .env settings."""
import datetime as dt
import json
import msvcrt
import os
from pathlib import Path
from queue import Queue, Empty
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import tkinter as tk
import webbrowser

from dotenv import dotenv_values
from instagram_preview import IST, ROOT, SCHEDULE, WORKFLOW, check_workflow

EXPORT = ROOT / "Daily Instagram Product Post.json"
DATABASE = Path.home() / ".n8n" / "database.sqlite"
HISTORY = f"http://localhost:5678/workflow/{WORKFLOW}/executions"
MARKER = "// End single-date override\n"


def now():
    return dt.datetime.now(IST)


def schedule_defaults(path=ROOT / ".env"):
    # Keep project secrets out of the n8n process environment.
    settings = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
    value = (settings.get("INSTAGRAM_POST_TIME") or "").strip()
    mode = (settings.get("INSTAGRAM_SCHEDULE_MODE") or "").strip().lower()
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("Set INSTAGRAM_POST_TIME in .env to HH:MM, for example 14:30.")
    if mode not in ("today", "daily"):
        raise ValueError("Set INSTAGRAM_SCHEDULE_MODE in .env to today or daily.")
    return value, mode == "today"


def read():
    db = sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        row = db.execute("""SELECT w.*, s.projectId,
          EXISTS(SELECT 1 FROM execution_entity e WHERE e.workflowId=w.id
                 AND e.status IN ('running','new','waiting')) busy,
          EXISTS(SELECT 1 FROM workflow_publication_trigger_status t
                 WHERE t.workflowId=w.id AND t.versionId=w.versionId
                 AND t.triggerKind='in-memory' AND t.status='activated') ready
          FROM workflow_entity w JOIN shared_workflow s ON s.workflowId=w.id
          WHERE w.id=? AND s.role='workflow:owner'""", (WORKFLOW,)).fetchone()
        if not row:
            raise RuntimeError("This PC's Instagram workflow was not found.")
        return dict(row)
    finally:
        db.close()


def state(row):
    return json.loads(row["staticData"] or "{}")


def receipt(row):
    return state(row).get("global", {}).get("lastPost", {})


def current(row):
    wf = {k: json.loads(row[k]) for k in ("nodes", "connections", "settings")}
    wf.update(name=row["name"], active=False)
    if wf["settings"].get("timezone") != "Asia/Kolkata":
        raise RuntimeError("Set the workflow timezone to Asia/Kolkata first.")
    return wf


def trigger(wf):
    found = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.scheduleTrigger"]
    if len(found) != 1 or found[0].get("disabled"):
        raise RuntimeError("Expected one enabled Instagram schedule.")
    return found[0]


def daily_time(wf):
    node = trigger(wf)
    rules = node["parameters"]["rule"]["interval"]
    if (rules[0].get("field") != "days" or rules[0].get("daysInterval") != 1
            or len(rules) > 1 and not node.get("notes", "").startswith("One-time run: ")):
        raise RuntimeError("The schedule was customized. Review it in n8n.")
    return dt.time(rules[0]["triggerAtHour"], rules[0]["triggerAtMinute"])


def target(value, once, clock, last_post):
    try:
        parsed = dt.datetime.strptime(value.strip(), "%H:%M").time()
    except ValueError:
        raise ValueError("Enter a 24-hour time such as 14:30.") from None
    when = dt.datetime.combine(clock.date(), parsed, IST)
    posted = last_post.get("date") == clock.date().isoformat()
    if once and posted:
        raise ValueError("A post is already recorded today. The daily limit is one.")
    if not once and (posted or when < clock.replace(second=0, microsecond=0)):
        when += dt.timedelta(days=1)
    if when - clock < dt.timedelta(minutes=2):
        raise ValueError("Choose a time at least two minutes ahead to allow n8n to save.")
    return when


def configure(original, when, once):
    old = trigger(original)["name"]
    daily = daily_time(original) if once else when.time()
    wf = json.loads(json.dumps(original).replace(old, SCHEDULE))
    node = trigger(wf)
    rules = [{"field": "days", "daysInterval": 1, "triggerAtHour": daily.hour,
              "triggerAtMinute": daily.minute}]
    node["parameters"]["rule"]["interval"] = rules
    node.pop("notes", None)
    nodes = {n["name"]: n for n in wf["nodes"]}
    pick = nodes["Choose one product"]["parameters"]
    code = pick["jsCode"].split(MARKER)[-1]
    heading = f"## Daily post at {daily:%H:%M} IST"
    if once and when.time() != daily:
        # Cron has no year field. Only permit this extra time on the selected date.
        # Suppress the usual daily run on that date even when it occurs earlier.
        stamp = when.strftime("%Y-%m-%d %H:%M")
        node["notes"] = "One-time run: " + stamp + " IST"
        rules.append({"field": "cronExpression",
                      "expression": f"0 {when.minute} {when.hour} {when.day} {when.month} *"})
        heading += f" | Override on {stamp} IST"
        code = (
            "if ($execution.mode === 'production' && $('Instagram schedule (IST)').isExecuted) {\n"
            "  const event = $('Instagram schedule (IST)').first().json;\n"
            "  const at = String(event?.timestamp || '').slice(0,16);\n"
            f"  const override = '{when:%Y-%m-%dT%H:%M}';\n"
            "  if (!at || (at.slice(0,10) === override.slice(0,10) ? at !== override : "
            "at.slice(11) === override.slice(11))) return [];\n"
            "}\n" + MARKER + code)
    pick["jsCode"] = code
    note = nodes["Publishing instructions"]["parameters"]
    note["content"] = heading + "\n" + note["content"].partition("\n")[2]
    return wf


def cli(*args):
    env = dict(os.environ, N8N_RUNNERS_BROKER_PORT="5796",
               N8N_DIAGNOSTICS_ENABLED="false", N8N_VERSION_NOTIFICATIONS_ENABLED="false")
    result = subprocess.run([shutil.which("n8n.cmd"), *args], env=env, cwd=Path.home(),
                            capture_output=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError(f"n8n {args[0]} failed. Check the workflow in n8n.")


def publish(wf, original):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "workflow.json"
        path.write_text(json.dumps(dict(wf, id=WORKFLOW, staticData=state(original),
                                         pinData=json.loads(original["pinData"] or "{}"))), "utf8")
        cli("import:workflow", "--input=" + str(path), "--projectId=" + original["projectId"])
    draft = read()
    if current(draft) != wf or receipt(draft) != receipt(original):
        raise RuntimeError("Schedule verification failed before activation.")
    cli("publish:workflow", "--id=" + WORKFLOW, "--versionId=" + draft["versionId"])
    for _ in range(25):
        row = read()
        if row["active"] and draft["versionId"] == row["activeVersionId"] and row["ready"]:
            return
        time.sleep(1)
    raise RuntimeError("n8n has not confirmed activation. Check its Executions tab.")


def save(when, once, version):
    with (ROOT / ".instagram-preview.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("Another preview or schedule update is running.") from None
        check_workflow()
        row = read()
        if (not row["active"] or version != row["versionId"] or version != row["activeVersionId"]
                or row["busy"] or not row["ready"]):
            raise RuntimeError("Workflow changed, offline or busy. Refresh n8n and reopen the scheduler.")
        old = current(row)
        if old != json.loads(EXPORT.read_text("utf8")):
            raise RuntimeError("Local export differs from n8n. Review changes in the editor first.")
        settings = schedule_defaults()
        if settings != (when.strftime("%H:%M"), once):
            raise RuntimeError("The .env time changed. Waiting for the latest settings.")
        planned, _ = schedule_plan(settings, row, now())
        if planned != when:
            raise RuntimeError("The selected day changed. Check the time and try again.")
        new = configure(old, when, once)
        try:
            publish(new, row)
        except Exception:
            after = read()
            if not after["active"] and not after["busy"] and current(after) == new:
                publish(old, row)
            raise
        with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=ROOT, delete=False) as f:
            json.dump(new, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(f.name, EXPORT)


def override_time(wf):
    note = trigger(wf).get("notes", "")
    if note.startswith("One-time run: "):
        return dt.datetime.strptime(note, "One-time run: %Y-%m-%d %H:%M IST").replace(tzinfo=IST)
    return None


def schedule_plan(settings, row, clock):
    """Return a change only if the effective saved time differs from n8n."""
    value, once = settings
    wf = current(row)
    daily = daily_time(wf).strftime("%H:%M")
    override = override_time(wf)
    if not row["active"] or row["activeVersionId"] != row["versionId"] or not row["ready"]:
        raise RuntimeError("n8n is inactive or has an unpublished edit. Check the editor.")
    if once and override and value == override.strftime("%H:%M"):
        # Do not turn yesterday's one-time choice into a new post on restart.
        if override.date() < clock.date():
            return None, "One-time setting expired. The daily schedule continues."
        return None, f"One-time schedule saved for {override:%d %b %Y at %H:%M} IST."
    if value == daily and override is None:
        return None, f"Daily schedule active at {daily} IST."
    if row["busy"]:
        raise RuntimeError("Waiting for the current n8n execution to finish.")
    when = target(value, once, clock, receipt(row))
    normal = dt.datetime.combine(clock.date(), daily_time(wf), IST)
    due = [normal] + ([override] if override else [])
    if (receipt(row).get("date") != clock.date().isoformat()
            and any(-90 < (t - clock).total_seconds() < 120 for t in due)):
        raise RuntimeError("Current schedule is due. Waiting for the execution to finish.")
    return when, f"Applying {when:%d %b %Y at %H:%M} IST to n8n..."


def show():
    window = tk.Tk()
    window.title("AquaCart | Instagram schedule")
    window.configure(bg="#eff6f4", padx=26, pady=22)
    window.resizable(False, False)
    window.geometry("+105+70")
    events = Queue()
    pending = False
    seen = None
    changed_at = 0
    failed = None

    def label(text, size=11, color="#244c47", bold=False):
        item = tk.Label(window, text=text, fg=color, bg="#eff6f4", anchor="w",
                        justify="left", wraplength=460, font=("Segoe UI", size, "bold" if bold else "normal"))
        item.pack(fill="x", pady=5)
        return item

    label("AquaCart    /    Instagram", 11, "#016454", True)
    label("Instagram schedule", 21, "#123533", True)
    clock_label = label("")
    label("SAVED IN .ENV", 10, "#006958", True)
    selected = label("", 16, bold=True)
    active = label("")
    status = label("Reading schedule...", 11, "#006958", True)
    label("Edit INSTAGRAM_POST_TIME and INSTAGRAM_SCHEDULE_MODE in .env. "
          "Save to update public posting automatically while this window is open. "
          "Use 24-hour India time, at least two minutes ahead.", 10)
    label("Closing this window stops syncing edits. The saved n8n schedule keeps running.", 10)

    def work(when, only, version):
        try:
            save(when, only, version)
            active_model = current(read())
            extra = override_time(active_model)
            if not ((only and extra == when) or (extra is None and daily_time(active_model) == when.time())):
                raise RuntimeError("Could not confirm the saved time. Check n8n before retrying.")
            events.put(None)
        except (ValueError, RuntimeError) as exc:
            events.put(str(exc))
        except Exception as exc:
            events.put(f"Could not verify the change ({type(exc).__name__}). Check n8n.")

    def retry():
        nonlocal failed, seen
        if not pending:
            seen = failed = None

    tk.Button(window, text="Retry sync", command=retry, bg="#006958", fg="white",
              font=("Segoe UI", 11, "bold"), relief="flat", pady=7).pack(fill="x", pady=8)
    tk.Button(window, text="Open n8n executions", command=lambda: webbrowser.open(HISTORY),
              font=("Segoe UI", 10)).pack(fill="x")

    def refresh():
        nonlocal pending, seen, changed_at, failed
        clock = now()
        clock_label.config(text=f"India time now   {clock:%d %b %Y, %H:%M:%S} IST")
        if pending:
            try:
                failed = events.get_nowait()
                pending = False
            except Empty:
                return
        row = read()
        wf = current(row)
        active.config(text=f"n8n daily time   {daily_time(wf):%H:%M} IST" +
                      ("   ·   Posted today" if receipt(row).get("date") == clock.date().isoformat() else ""))
        try:
            settings = schedule_defaults()
        except (OSError, ValueError):
            selected.config(text="Check .env")
            seen = None
            raise
        value, once = settings
        selected.config(text=value + " IST    /    " + ("Today only" if once else "Daily"))
        if once and dt.datetime.fromtimestamp((ROOT / ".env").stat().st_mtime, IST).date() != clock.date():
            status.config(text="Today's override has expired. The daily schedule continues.", fg="#244c47")
            return
        if settings != seen:
            seen, changed_at, failed = settings, time.monotonic(), None
        if failed:
            status.config(text=failed, fg="#91341e")
            return
        when, message = schedule_plan(settings, row, clock)
        if when and time.monotonic() - changed_at < 2:
            status.config(text="Waiting for the saved settings to settle...", fg="#244c47")
            return
        status.config(text=message, fg="#006958")
        if when:
            pending = True
            threading.Thread(target=work, args=(when, once, row["versionId"]), daemon=False).start()

    def tick():
        try:
            refresh()
        except (RuntimeError, ValueError) as exc:
            status.config(text=str(exc), fg="#91341e")
        except (OSError, sqlite3.Error, KeyError, TypeError, IndexError):
            status.config(text="Cannot read .env or n8n. Check the local installation.", fg="#91341e")
        window.after(1000, tick)

    window.protocol("WM_DELETE_WINDOW", lambda: None if pending else window.destroy())
    tick()
    window.mainloop()


if __name__ == "__main__":
    show()

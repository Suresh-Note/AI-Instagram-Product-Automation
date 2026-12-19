"""Open the next product preview and the last published Instagram post together."""
import base64
import datetime as dt
from html import escape
import json
import msvcrt
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from string import Template
import sys
import tempfile
from urllib.request import urlopen
import webbrowser

import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
WORKFLOW = "YOUR_N8N_WORKFLOW_ID"
MANUAL = "Preview without posting"
REVIEW = "Review image and caption"
SCHEDULE = "Instagram schedule (IST)"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
LAST_POST = ROOT / ".instagram-last-post.json"
POST_URL = re.compile(r"https://(?:www\.)?instagram\.com/(?:p|reel)/[A-Za-z0-9_-]+/?")


def check_workflow():
    # The CLI runs the saved draft. Check its manual trigger and publication
    # guards before running it, even when the published version is different.
    database = Path.home() / ".n8n" / "database.sqlite"
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT nodes, connections FROM workflow_entity WHERE id=?",
                         (WORKFLOW,)).fetchone()
    db.close()
    if not row:
        raise RuntimeError("The local Daily Instagram Product Post workflow was not found.")
    nodes = json.loads(row[0])
    index = {node["name"]: node for node in nodes}
    connections = json.loads(row[1])
    guards = ("Prepare Instagram post", "Scheduled execution?")
    if (nodes[0]["name"] != MANUAL or nodes[0]["type"] != "n8n-nodes-base.manualTrigger"
            or any(index[name].get("disabled") for name in (MANUAL, REVIEW, *guards))
            or any("!$('Preview without posting').isExecuted" not in json.dumps(index[name]["parameters"])
                   for name in guards)
            or connections["Scheduled execution?"]["main"][1][0]["node"] != REVIEW
            or connections.get(REVIEW)):
        raise RuntimeError("Manual preview safeguards have changed. Check the workflow in n8n.")
    if index["Use offline samples?"]["parameters"]["conditions"]["conditions"][0]["leftValue"] is not False:
        raise RuntimeError("Set 'Use offline samples?' to false and save the workflow for a live preview.")


def read_preview(stdout):
    # n8n may print startup diagnostics around its JSON, including runner messages.
    for start in re.finditer(r"(?m)^\{[ \t]*\r?$", stdout):
        try:
            result = json.JSONDecoder().raw_decode(stdout, start.start())[0]["data"]["resultData"]
        except (ValueError, KeyError, TypeError):
            continue
        runs = result["runData"]
        if result.get("error"):
            failed = result.get("lastNodeExecuted", "unknown step")
            raise RuntimeError(f"n8n failed at {failed}. Check Executions in the editor.")
        if (result.get("lastNodeExecuted") != REVIEW or MANUAL not in runs
                or any(n in runs for n in (SCHEDULE, "Every day at 9 AM IST",
                                            "Publish to Instagram", "Create Instagram container"))):
            raise RuntimeError("The workflow did not finish on the manual preview path.")
        post = runs[REVIEW][-1]["data"]["main"][0][0]["json"]
        if post.get("publish") is not False or not post["caption"].strip():
            raise RuntimeError("Missing preview confirmation or caption.")
        if not post["imageUrl"].startswith("https://res.cloudinary.com/"):
            raise RuntimeError("No Cloudinary image URL in the preview.")
        return post
    raise RuntimeError("n8n returned no preview. Check the most recent run in Executions.")


def generate():
    check_workflow()
    cli = shutil.which("n8n.cmd")
    if not cli:
        raise RuntimeError("n8n.cmd was not found on PATH.")
    # Keep the CLI runner separate from the active schedule server.
    env = dict(os.environ, N8N_RUNNERS_BROKER_PORT="5795", N8N_DIAGNOSTICS_ENABLED="false",
               N8N_VERSION_NOTIFICATIONS_ENABLED="false", GENERIC_TIMEZONE="Asia/Kolkata")
    proc = subprocess.run([cli, "execute", "--id=" + WORKFLOW, "--rawOutput"],
                          cwd=Path.home(), env=env, capture_output=True, timeout=660)
    # Never write the complete execution or credentials to the report or console.
    post = read_preview(proc.stdout.decode("utf-8", errors="replace"))
    if proc.returncode:
        raise RuntimeError("n8n exited with an error. Check the latest execution.")
    return post


def save_result(post):
    with urlopen(post["imageUrl"], timeout=40) as response:
        jpeg = response.read(12_000_001)
    if not jpeg.startswith(b"\xff\xd8\xff") or len(jpeg) > 12_000_000:
        raise RuntimeError("The hosted file is not a supported JPEG.")
    template = Template((ROOT / "preview-template.html").read_text(encoding="utf-8"))
    html = template.substitute(
        photo=base64.b64encode(jpeg).decode("ascii"),
        caption=escape(post["caption"]), product=escape(post["product"]),
        code=escape(post["productId"]), url=escape(post["imageUrl"]),
        timestamp=dt.datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST"), workflow=WORKFLOW)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        for filename, content in [("Instagram-preview.jpg", jpeg),
                                  ("Instagram-caption.txt", post["caption"].encode("utf-8")),
                                  ("Instagram-result.html", html.encode("utf-8"))]:
            temp = Path(tmp) / filename
            temp.write_bytes(content)
            temp.replace(ROOT / filename)
    return ROOT / "Instagram-result.html"


def published_url():
    """Resolve the most recent n8n publication receipt, never the preview."""
    database = Path.home() / ".n8n" / "database.sqlite"
    media_id = None
    try:
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
            row = db.execute("SELECT staticData FROM workflow_entity WHERE id=?", (WORKFLOW,)).fetchone()
        db.close()
        receipt = json.loads(row[0] or "{}").get("global", {}).get("lastPost", {})
        media_id = str(receipt.get("mediaId", ""))
        if not media_id.isdigit():
            return None
        token = dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False).get("INSTAGRAM_ACCESS_TOKEN")
        if token:
            response = requests.get(
                f"https://graph.facebook.com/v26.0/{media_id}",
                params={"fields": "id,permalink"},
                headers={"Authorization": "Bearer " + token},
                timeout=6, allow_redirects=False,
            )
            response.raise_for_status()
            data = response.json()
            url = data.get("permalink", "")
            if data.get("id") == media_id and POST_URL.fullmatch(url):
                try:
                    LAST_POST.write_text(json.dumps({"id": media_id, "url": url}), encoding="utf8")
                except OSError:
                    pass
                return url
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, requests.RequestException):
        pass
    try:
        cached = json.loads(LAST_POST.read_text(encoding="utf8"))
        if media_id and cached.get("id") == media_id and POST_URL.fullmatch(cached.get("url", "")):
            return cached["url"]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def open_results(page, permalink):
    urls = [page.resolve().as_uri()]
    if permalink and POST_URL.fullmatch(permalink):
        urls.append(permalink)
        print("Opening the preview and the latest published Instagram post.")
    else:
        print("No verified Instagram link available. Opening only the preview.")
    # Keep both tabs together and separate from other windows during the demo.
    for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if not os.environ.get(name):
            continue
        chrome = Path(os.environ[name]) / "Google/Chrome/Application/chrome.exe"
        if chrome.is_file():
            try:
                subprocess.Popen([str(chrome), "--new-window", *urls])
                return
            except OSError:
                break
    for url in urls:
        webbrowser.open_new_tab(url)


def main():
    with (ROOT / ".instagram-preview.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("A preview is already running. Wait for its result window.") from None
        print("[2/3] Reading products and generating a fresh image and caption. Please wait...")
        post = generate()
        print("[3/3] Saving the image, caption and hashtags...")
        page = save_result(post)
        print("Preview ready. No Instagram post was made.")
        print(page)
        if os.environ.get("AQUACART_NO_BROWSER") != "1":
            open_results(page, published_url())


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        sys.exit(str(exc))
    except subprocess.TimeoutExpired:
        sys.exit("Preview timed out. Check n8n Executions before running again.")
    except (OSError, ValueError, sqlite3.Error, KeyError, IndexError, TypeError) as exc:
        sys.exit(f"Preview error ({type(exc).__name__}). Check n8n, your connection and folder access.")

"""Ludo server: serves the game and relays online rooms over WebSockets.

The game itself runs in each player's browser. The server only keeps small
room documents in memory and tells every subscribed player when one changes.
"""
import json
import os
import re
import threading
import time

from flask import Flask, jsonify, request, send_from_directory
from flask_socketio import SocketIO, emit

BASE = os.path.dirname(os.path.abspath(__file__))


def find_web_root():
    """Find the folder holding index.html.

    Accepts a folder named static in any capitalisation (Static, STATIC), or the files
    sitting next to app.py, because uploads through the GitHub web page often change these.
    """
    candidates = [os.path.join(BASE, n) for n in sorted(os.listdir(BASE))
                  if n.lower() == "static" and os.path.isdir(os.path.join(BASE, n))]
    candidates.append(BASE)
    for folder in candidates:
        for n in os.listdir(folder):
            if n.lower() == "index.html":
                return folder
    return None


WEB_ROOT = find_web_root()
WEB_FILES = {
    "index.html": "text/html",
    "sw.js": "text/javascript",
    "manifest.webmanifest": "application/manifest+json",
    "icon.svg": "image/svg+xml",
}

app = Flask(__name__, static_folder=None)
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

PATH_RE = re.compile(r"^rooms/[A-Z0-9]{4,8}(/[A-Za-z0-9_.:@+~-]{1,64}){0,3}$")
MAX_DOC_BYTES = 20000
MAX_DOCS = 5000
ROOM_TTL_SECONDS = 6 * 60 * 60

docs = {}   # path -> dict
subs = {}   # socket id -> {sub id: (kind, path)}
lock = threading.Lock()


def parent(path):
    return path.rsplit("/", 1)[0]


def doc_snap(path):
    data = docs.get(path)
    return {"id": path.rsplit("/", 1)[-1], "exists": data is not None, "data": data}


def col_snap(path):
    return [doc_snap(p) for p in docs if parent(p) == path]


def notify(path):
    """Tell every subscriber whose document or collection changed."""
    for sid, mine in list(subs.items()):
        for sub_id, (kind, sub_path) in list(mine.items()):
            if kind == "doc" and sub_path == path:
                socketio.emit("snap", {"id": sub_id, "x": doc_snap(path)}, to=sid)
            elif kind == "col" and sub_path == parent(path):
                socketio.emit("snap", {"id": sub_id, "x": col_snap(sub_path)}, to=sid)


def prune_old_rooms():
    cutoff = (time.time() - ROOM_TTL_SECONDS) * 1000
    for path, data in list(docs.items()):
        if path.count("/") == 1 and data.get("created", 0) < cutoff:
            drop_room(path.split("/")[1])


def drop_room(code):
    prefix = "rooms/" + code
    gone = [p for p in docs if p == prefix or p.startswith(prefix + "/")]
    for p in gone:
        del docs[p]
    for p in gone:
        notify(p)


def valid(path):
    return isinstance(path, str) and len(path) < 200 and PATH_RE.match(path) is not None


@socketio.on("get")
def on_get(path):
    if not valid(path):
        return {"id": "", "exists": False, "data": None}
    with lock:
        return doc_snap(path)


@socketio.on("set")
def on_set(msg):
    path, data = msg.get("path"), msg.get("data")
    if not valid(path) or not isinstance(data, dict):
        return {"ok": False}
    if len(json.dumps(data)) > MAX_DOC_BYTES:
        return {"ok": False}
    with lock:
        if path not in docs:
            if len(docs) >= MAX_DOCS:
                prune_old_rooms()
            if len(docs) >= MAX_DOCS:
                return {"ok": False}
        is_room = path.count("/") == 1
        docs[path] = data
        notify(path)
        if is_room and data.get("status") == "closed":
            drop_room(path.split("/")[1])
    return {"ok": True}


@socketio.on("del")
def on_del(path):
    if not valid(path):
        return {"ok": False}
    with lock:
        if path in docs:
            del docs[path]
            notify(path)
    return {"ok": True}


@socketio.on("sub")
def on_sub(msg):
    sub_id, kind, path = msg.get("id"), msg.get("kind"), msg.get("path")
    if not valid(path) or kind not in ("doc", "col") or not isinstance(sub_id, str):
        return
    with lock:
        mine = subs.setdefault(request.sid, {})
        if len(mine) > 40:
            return
        mine[sub_id] = (kind, path)
        x = doc_snap(path) if kind == "doc" else col_snap(path)
    emit("snap", {"id": sub_id, "x": x})


@socketio.on("unsub")
def on_unsub(sub_id):
    with lock:
        subs.get(request.sid, {}).pop(sub_id, None)


@socketio.on("disconnect")
def on_disconnect():
    with lock:
        subs.pop(request.sid, None)


@app.route("/")
def index():
    return web_file("index.html")


@app.route("/<path:name>")
def web_file(name):
    """Serve only the four game files, never the server code."""
    if name not in WEB_FILES or WEB_ROOT is None:
        if name == "index.html" and WEB_ROOT is None:
            found = sorted(os.listdir(BASE))
            return ("index.html was not found next to app.py. Files seen: " + ", ".join(found)
                    + ". Upload index.html, sw.js, manifest.webmanifest and icon.svg inside a folder named static."), 404
        return "Not found", 404
    real = next((n for n in os.listdir(WEB_ROOT) if n.lower() == name.lower()), name)
    resp = send_from_directory(WEB_ROOT, real, mimetype=WEB_FILES[name])
    if name in ("index.html", "sw.js"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/healthz")
def healthz():
    return jsonify(ok=True, web_root=os.path.basename(WEB_ROOT) if WEB_ROOT else None,
                   rooms=sum(1 for p in docs if p.count("/") == 1))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    socketio.run(app, host="0.0.0.0", port=port, allow_unsafe_werkzeug=True)

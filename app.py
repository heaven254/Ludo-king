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

app = Flask(__name__, static_folder="static", static_url_path="")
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
    return send_from_directory(app.static_folder, "index.html")


@app.route("/healthz")
def healthz():
    return jsonify(ok=True, rooms=sum(1 for p in docs if p.count("/") == 1))


@app.route("/sw.js")
def service_worker():
    resp = send_from_directory(app.static_folder, "sw.js", mimetype="text/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    socketio.run(app, host="0.0.0.0", port=port, allow_unsafe_werkzeug=True)

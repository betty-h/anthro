import logging
import json
import os
from flask import Flask, request, jsonify, Response
from flask_cors import CORS
from datetime import datetime, timezone
from pathlib import Path
from collections import defaultdict, Counter

# ─── Configure log file path (override with LOG_PATH env var for local dev) ───
PERSISTENT_LOG_PATH = Path(os.getenv("LOG_PATH", "/data/logs.jsonl"))
PERSISTENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
PERSISTENT_LOG_PATH.touch(exist_ok=True)

# ─── Configure console logging ───
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler()]
)

app = Flask(__name__)
CORS(app)

# ─── Health check ───
@app.route("/", methods=["GET"])
def home():
    return "Server is running!", 200

# ─── Log an event ───
@app.route("/", methods=["POST"])
def log_data():
    data = request.get_json() or {}
    data["server_timestamp"] = datetime.now(timezone.utc).isoformat()
    data["version"] = data.get("version", 0)

    # Append full event to JSON-Lines file (for raw backup)
    with PERSISTENT_LOG_PATH.open("a") as f:
        f.write(json.dumps(data) + "\n")

    logging.info(f"Logged event: {data}")
    return jsonify({"status": "success"}), 200

# ─── Raw JSON-Lines endpoint ───
@app.route("/raw-logs", methods=["GET"])
def raw_logs():
    text = PERSISTENT_LOG_PATH.read_text() if PERSISTENT_LOG_PATH.exists() else ""
    return Response(text, mimetype="text/plain"), 200

# ─── Grouped sessions endpoint ───
@app.route("/sessions2", methods=["GET"])
def get_sessions():
    # 1) Load all raw events
    raw = []
    if PERSISTENT_LOG_PATH.exists():
        with PERSISTENT_LOG_PATH.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    if not raw:
        return jsonify([]), 200

    # 2) Group by sessionId
    by_sess = defaultdict(list)
    for e in raw:
        sid = e.get("sessionId")
        if sid:
            by_sess[sid].append(e)

    # 3) Build session summaries
    sessions = []
    for sid, evts in by_sess.items():
        evts.sort(key=lambda e: e.get("server_timestamp", ""))

        # Choose most common version
        versions = [e.get("version", 0) for e in evts]
        version = Counter(versions).most_common(1)[0][0] if versions else 0

        # Bucket events by article index and capture totalTime
        by_art = defaultdict(list)
        total_time = None

        for e in evts:
            if e.get("event") == "sessionComplete":
                total_time = e.get("totalTime")
            else:
                art_idx = e.get("article", 0)
                by_art[art_idx].append(e)

        # Build per-article summaries
        articles = []
        for art_idx in sorted(by_art.keys()):
            events = by_art[art_idx]

            # Reading time
            done_reading_events = [x for x in events if x.get("event") == "doneReading"]
            done_reading_events.sort(key=lambda x: x.get("server_timestamp", ""))
            dr = done_reading_events[-1] if done_reading_events else None
            time_spent = dr.get("timeSpent") if dr else None

            # Collect all answers for this article
            submit_events = [x for x in events if x.get("event") == "submitAnswer"]
            for se in submit_events:
                if "questionIndex" not in se:
                    se["questionIndex"] = 0  # Backward compatibility

            # Keep only latest submission per questionIndex
            latest_by_q = {}
            for se in sorted(submit_events, key=lambda x: x.get("server_timestamp", "")):
                qidx = se.get("questionIndex")
                latest_by_q[qidx] = se

            # Build simplified answers list (no timestamps)
            answers = []
            for qidx in sorted(latest_by_q.keys()):
                se = latest_by_q[qidx]
                answers.append({
                    "questionIndex": qidx,
                    "answer": se.get("answer")
                })

            articles.append({
                "article": art_idx,
                "timeSpent": time_spent,
                "answers": answers
            })

        sessions.append({
            "sessionId": sid,
            "version": version,
            "articles": articles,
            "totalTime": total_time
        })

    return jsonify(sessions), 200

# ─── Run server ───
if __name__ == "__main__":
    port = int(os.getenv("PORT", 5001))
    app.run(host="0.0.0.0", port=port)

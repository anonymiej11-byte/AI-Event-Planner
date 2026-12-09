import uuid, threading
from flask import Flask, render_template, request, jsonify
from agents import run_plan

app = Flask(__name__)
jobs = {}


def worker(job_id, event):
    job = jobs[job_id]
    try:
        job["result"] = run_plan(
            event, on_log=lambda a, m: job["log"].append({"agent": a, "message": m})
        )
    except Exception as e:
        job["error"] = str(e)
    job["done"] = True


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/start", methods=["POST"])
def start():
    d = request.get_json(force=True)
    try:
        event = {
            "type": str(d["type"]).strip()[:80],
            "date": str(d["date"]),
            "budget": float(d["budget"]),
            "guests": int(d["guests"]),
            "currency": str(d.get("currency", "NGN"))[:5],
        }
        assert event["type"] and event["budget"] > 0 and event["guests"] > 0
    except Exception:
        return jsonify({"error": "Please fill in all fields with valid values."}), 400
    job_id = uuid.uuid4().hex
    jobs[job_id] = {"log": [], "done": False, "result": None, "error": None}
    threading.Thread(target=worker, args=(job_id, event), daemon=True).start()
    return jsonify({"id": job_id})


@app.route("/status/<job_id>")
def status(job_id):
    job = jobs.get(job_id)
    if not job:
        return jsonify({"error": "Unknown job"}), 404
    return jsonify(job)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
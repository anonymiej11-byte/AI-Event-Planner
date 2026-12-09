import os, json, re
from dotenv import load_dotenv
from google import genai

load_dotenv()
client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
MODEL = "models/gemini-4-hydrogen"
MAX_ROUNDS = 3
SECTIONS = ["schedule", "budget", "checklist"]


# ---------- LLM helpers ----------
def _extract_text(interaction):
    step = interaction.steps[-1]
    if getattr(step, "text", None):
        return step.text
    parts = getattr(step, "content", None)
    if parts:
        if isinstance(parts, str):
            return parts
        return "".join(getattr(p, "text", "") or "" for p in parts)
    return str(step)  # fallback so we can see the structure if something is off


def ask(system, prompt):
    interaction = client.interactions.create(
        model=MODEL,
        input=f"{system}\n\n{prompt}",
        generation_config={"max_output_tokens": 8192, "thinking_level": "low"},
    )
    return _extract_text(interaction)


def ask_json(system, prompt):
    for _ in range(2):  # one retry if JSON is broken
        text = ask(system + "\nReturn ONLY valid JSON. No markdown, no commentary.", prompt)
        try:
            return json.loads(text[text.index("{"): text.rindex("}") + 1])
        except Exception:
            prompt += "\n\nYour last reply was not valid JSON. Reply with JSON only."
    raise ValueError("Model did not return valid JSON:\n" + text)


# ---------- The three agents ----------
def mastermind(event):
    system = ("You are the Mastermind, a senior event planner. Break the job into steps "
              "and give clear instructions for each. The sections are exactly: schedule, budget, checklist.")
    prompt = (f"Event: {json.dumps(event)}\n"
              'Return {"steps":[{"section":"schedule|budget|checklist","instructions":"..."}]} '
              "with exactly one step per section. Instructions must mention the key constraints "
              "(total budget, guest count, date, event type).")
    return ask_json(system, prompt).get("steps", [])


FORMATS = {
    "schedule": '{"schedule":[{"start":"HH:MM","end":"HH:MM","activity":"..."}]} (24h time, in order, no overlaps)',
    "budget": '{"budget":[{"category":"...","amount":number,"note":"..."}]} (amounts must add up to the total budget)',
    "checklist": '{"checklist":[{"item":"...","due":"e.g. 2 weeks before","priority":"high|medium|low"}]}',
}


def workhorse(section, instructions, event, previous=None, issues=None):
    system = "You are the Workhorse. You complete one planning step carefully and practically."
    prompt = f"Event: {json.dumps(event)}\nSection: {section}\nInstructions: {instructions}\n"
    if previous is not None:
        prompt += f"Your previous draft: {json.dumps(previous)}\n"
    if issues:
        prompt += f"FIX these problems found by the reviewer: {json.dumps(issues)}\n"
    prompt += f"Return JSON in this exact shape: {FORMATS[section]}"
    return ask_json(system, prompt)[section]


def devils_advocate(event, draft, code_issues):
    system = ("You are the Devil's Advocate. Hunt for mistakes and risks: overspending, "
              "clashing or unrealistic timings, forgotten items, things that don't fit the "
              "event type or guest count. Be strict but fair.")
    prompt = (f"Event: {json.dumps(event)}\nDraft plan: {json.dumps(draft)}\n"
              f"Automatic checks already found: {json.dumps(code_issues)}\n"
              'Return {"approved":true|false,"issues":[{"section":"schedule|budget|checklist","problem":"..."}]}. '
              "Approve only if there are no real problems.")
    return ask_json(system, prompt)


# ---------- Hard checks done in code (don't trust the model with math) ----------
def _mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def check_plan(event, draft):
    issues = []
    try:
        total = sum(float(x["amount"]) for x in draft.get("budget", []))
        budget = float(event["budget"])
        if total > budget:
            issues.append({"section": "budget", "problem": f"Budget items total {total:g}, which exceeds the budget of {budget:g}."})
        elif total < budget * 0.95:
            issues.append({"section": "budget", "problem": f"Budget items total only {total:g} of {budget:g}. Allocate the full budget (include a contingency)."})
    except Exception:
        issues.append({"section": "budget", "problem": "Budget amounts are missing or not numbers."})
    try:
        slots = sorted(draft.get("schedule", []), key=lambda s: _mins(s["start"]))
        for a, b in zip(slots, slots[1:]):
            if _mins(a["end"]) > _mins(b["start"]):
                issues.append({"section": "schedule", "problem": f"'{a['activity']}' overlaps with '{b['activity']}'."})
        for s in slots:
            if _mins(s["end"]) <= _mins(s["start"]):
                issues.append({"section": "schedule", "problem": f"'{s['activity']}' ends before it starts."})
    except Exception:
        issues.append({"section": "schedule", "problem": "Schedule times must be HH:MM format."})
    return issues


# ---------- The team loop ----------
def run_plan(event, on_log=None):
    log = []

    def say(agent, message):
        log.append({"agent": agent, "message": message})
        if on_log:
            on_log(agent, message)

    say("Mastermind", "Breaking the event into steps: schedule, budget, checklist.")
    steps = mastermind(event)
    instr = {s.get("section"): s.get("instructions", "") for s in steps}

    draft = {}
    for sec in SECTIONS:
        say("Workhorse", f"Drafting {sec}...")
        draft[sec] = workhorse(sec, instr.get(sec, ""), event)

    approved = False
    for rnd in range(1, MAX_ROUNDS + 1):
        code_issues = check_plan(event, draft)
        review = devils_advocate(event, draft, code_issues)
        issues = review.get("issues", []) + code_issues
        if review.get("approved") and not code_issues:
            approved = True
            say("Devil's Advocate", f"Round {rnd}: no problems found. Approved.")
            break
        say("Devil's Advocate", f"Round {rnd}: found {len(issues)} issue(s), sending back.")
        for i in issues:
            say("Devil's Advocate", f"[{i.get('section')}] {i.get('problem')}")
        for sec in {i.get("section") for i in issues if i.get("section") in SECTIONS}:
            say("Workhorse", f"Fixing {sec}...")
            draft[sec] = workhorse(sec, instr.get(sec, ""), event, draft[sec],
                                   [i for i in issues if i.get("section") == sec])
    else:
        say("Mastermind", "Reached the review limit. Delivering the best version.")

    return {"plan": draft, "log": log, "approved": approved}


if __name__ == "__main__":
    test_event = {"type": "birthday party", "date": "2026-12-20", "budget": 500000, "guests": 40, "currency": "NGN"}
    result = run_plan(test_event, on_log=lambda a, m: print(f"[{a}] {m}"))
    print(json.dumps(result["plan"], indent=2))
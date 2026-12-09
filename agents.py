import os, json, time, datetime
import concurrent.futures
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
MODEL = os.environ.get("GEMINI_MODEL", "models/gemini-3.5-flash-lite")
MAX_ROUNDS = 2
SECTIONS = ["schedule", "budget", "checklist"]

_call_pool = concurrent.futures.ThreadPoolExecutor(max_workers=8)
_section_pool = concurrent.futures.ThreadPoolExecutor(max_workers=3)


# ---------- LLM helpers ----------
def _call(system, prompt, max_tokens):
    t = time.time()
    r = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=max_tokens,
            response_mime_type="application/json",
        ),
    )
    print(f"  [model call took {time.time() - t:.1f}s]")
    return r.text


def ask(system, prompt, max_tokens=3000):
    last = None
    for attempt in range(3):
        try:
            return _call_pool.submit(_call, system, prompt, max_tokens).result(timeout=40)
        except Exception as e:
            last = e
            print(f"  [call failed, retry {attempt + 1}]: {str(e)[:120]}")
            time.sleep(2)
    raise RuntimeError(f"Model call failed after 3 tries: {last!r}")


def ask_json(system, prompt, max_tokens=3000):
    text = ""
    for _ in range(2):
        text = ask(system + "\nReturn ONLY valid JSON. No markdown, no commentary.", prompt, max_tokens)
        try:
            clean = text.strip()
            if clean.startswith("```"):
                clean = clean.strip("`")
                clean = clean[clean.index("\n") + 1:] if "\n" in clean else clean
            return json.loads(clean)
        except Exception:
            try:
                return json.loads(text[text.index("{"): text.rindex("}") + 1])
            except Exception:
                prompt += "\n\nYour last reply was not valid JSON. Reply with JSON only."
    raise ValueError("Model did not return valid JSON:\n" + text)


# ---------- The three agents ----------
def mastermind(event):
    system = ("You are the Mastermind, a senior event planner. Break the job into steps "
              "and give short, specific instructions for each. Sections: schedule, budget, checklist.")
    prompt = (f"Event: {json.dumps(event)}\n"
              'Return {"steps":[{"section":"schedule|budget|checklist","instructions":"..."}]} '
              "with exactly one step per section, max 2 sentences each. Mention the key constraints: "
              "total budget, guest count, event type, and days_until_event (the checklist must be "
              "realistic for the time left). The budget must fund every vendor and item the event needs.")
    res = ask_json(system, prompt, 1200)
    return res if isinstance(res, list) else res.get("steps", [])


FORMATS = {
    "schedule": '{"schedule":[{"start":"HH:MM","end":"HH:MM","activity":"..."}]} '
                '(24h time, in order, no overlaps, 8 to 12 items, realistic durations including setup time)',
    "budget": '{"budget":[{"category":"...","amount":number,"note":"short reason"}]} '
              '(at least 7 categories that fund EVERY vendor or item mentioned in the schedule, for example venue, '
              'food, drinks, decor, cake or equipment, entertainment, photography, plus a contingency of about 5%; '
              'amounts MUST add up exactly to the total budget)',
    "checklist": '{"checklist":[{"item":"...","days_before_event":integer,"priority":"high|medium|low"}]} '
                 '(10 to 14 items; days_before_event is how many days before the event day the task must be '
                 'finished, 0 means the event day, and it must be between 0 and days_until_event)',
}


def workhorse(section, instructions, event, previous=None, issues=None):
    system = ("You are the Workhorse. You complete one planning step carefully and practically. "
              "Use realistic prices for the currency and market of the user (e.g. Nigerian prices for NGN). "
              "For the checklist, days_before_event must never be larger than days_until_event; if little "
              "time is left, put urgent tasks at the largest allowed value so they happen right away.")
    prompt = f"Event: {json.dumps(event)}\nSection: {section}\nInstructions: {instructions}\n"
    if previous is not None:
        prompt += f"Your previous draft: {json.dumps(previous)}\n"
    if issues:
        prompt += f"FIX these problems found by the reviewer: {json.dumps(issues)}\n"
    prompt += f"Return JSON in this exact shape: {FORMATS[section]}"
    res = ask_json(system, prompt, 3000)
    return res[section] if isinstance(res, dict) and section in res else res


def devils_advocate(event, draft, code_issues):
    system = ("You are the Devil's Advocate. Check the plan for MATERIAL problems only: overspending, "
              "unrealistic timings, forgotten essentials, items in the schedule that have no budget line, "
              "and things that don't fit the event type or guest count. Budget totals, schedule overlaps and "
              "checklist deadlines are verified by code, so do not report those. Do NOT nitpick or ask for "
              "extra detail. Report at most 4 issues. If there are no material problems, approve.")
    prompt = (f"Event: {json.dumps(event)}\nDraft plan: {json.dumps(draft)}\n"
              f"Automatic code checks already found: {json.dumps(code_issues)}\n"
              'Return {"approved":true|false,"issues":[{"section":"schedule|budget|checklist","problem":"..."}]}.')
    res = ask_json(system, prompt, 1500)
    return res if isinstance(res, dict) else {"approved": False, "issues": []}


# ---------- Hard checks done in code (don't trust the model with math) ----------
def _mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def check_plan(event, draft):
    issues = []
    # Budget
    try:
        items = draft.get("budget", [])
        total = sum(float(x["amount"]) for x in items)
        budget = float(event["budget"])
        if total > budget:
            issues.append({"section": "budget", "problem": f"Budget items total {total:g}, which exceeds the budget of {budget:g}."})
        elif total < budget * 0.95:
            issues.append({"section": "budget", "problem": f"Budget items total only {total:g} of {budget:g}. Allocate the full budget (include a contingency)."})
        if len(items) < 6:
            issues.append({"section": "budget", "problem": f"Budget has only {len(items)} categories. Add lines for every vendor or item in the schedule (decor, cake or equipment, entertainment, photography, etc.)."})
    except Exception:
        issues.append({"section": "budget", "problem": "Budget amounts are missing or not numbers."})
    # Schedule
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
    # Checklist deadlines
    try:
        limit = event.get("days_until_event")
        for c in draft.get("checklist", []):
            n = int(c["days_before_event"])
            if n < 0:
                issues.append({"section": "checklist", "problem": f"'{c['item']}' has a negative days_before_event."})
            elif limit is not None and n > limit:
                issues.append({"section": "checklist", "problem": f"'{c['item']}' is set {n} days before the event, but only {limit} days remain. Use {limit} or less."})
    except Exception:
        issues.append({"section": "checklist", "problem": "Every checklist item needs an integer days_before_event."})
    return issues


def _tidy(draft):
    try:
        draft["schedule"] = sorted(draft["schedule"], key=lambda s: _mins(s["start"]))
    except Exception:
        pass
    try:
        draft["checklist"] = sorted(draft["checklist"], key=lambda c: -int(c["days_before_event"]))
    except Exception:
        pass
    return draft


# ---------- The team loop ----------
def run_plan(event, on_log=None):
    log = []

    def say(agent, message):
        log.append({"agent": agent, "message": message})
        if on_log:
            on_log(agent, message)

    event = dict(event)
    try:
        d = datetime.date.fromisoformat(event["date"])
        event["days_until_event"] = max((d - datetime.date.today()).days, 0)
    except Exception:
        pass

    say("Mastermind", "Breaking the event into steps: schedule, budget, checklist.")
    steps = mastermind(event)
    instr = {s.get("section"): s.get("instructions", "") for s in steps}
    say("Mastermind", "Assigned all three steps to the Workhorse.")

    say("Workhorse", "Drafting schedule, budget and checklist in parallel...")
    futures = {sec: _section_pool.submit(workhorse, sec, instr.get(sec, ""), event) for sec in SECTIONS}
    draft = {sec: f.result() for sec, f in futures.items()}
    say("Workhorse", "First draft ready. Sending to the Devil's Advocate.")

    approved = False
    for rnd in range(1, MAX_ROUNDS + 1):
        code_issues = check_plan(event, draft)
        review = devils_advocate(event, draft, code_issues)
        issues = review.get("issues", []) + code_issues
        if review.get("approved") and not code_issues:
            approved = True
            say("Devil's Advocate", f"Round {rnd}: no material problems found. Approved.")
            break
        say("Devil's Advocate", f"Round {rnd}: found {len(issues)} issue(s), sending back.")
        for i in issues:
            say("Devil's Advocate", f"[{i.get('section')}] {i.get('problem')}")
        fix_secs = {i.get("section") for i in issues if i.get("section") in SECTIONS}
        if not fix_secs:
            break
        say("Workhorse", f"Fixing {', '.join(sorted(fix_secs))} in parallel...")
        fix_futures = {
            sec: _section_pool.submit(workhorse, sec, instr.get(sec, ""), event, draft[sec],
                                      [i for i in issues if i.get("section") == sec])
            for sec in fix_secs
        }
        for sec, f in fix_futures.items():
            draft[sec] = f.result()
    else:
        left = check_plan(event, draft)
        if left:
            say("Mastermind", "Review limit reached. Delivering the best version.")
        else:
            approved = True
            say("Devil's Advocate", "Final automatic check passed: budget adds up, the schedule has no clashes and every deadline fits the time left.")

    return {"plan": _tidy(draft), "log": log, "approved": approved}


if __name__ == "__main__":
    test_event = {"type": "birthday party", "date": "2026-12-20", "budget": 500000, "guests": 40, "currency": "NGN"}
    result = run_plan(test_event, on_log=lambda a, m: print(f"[{a}] {m}"))
    print(json.dumps(result["plan"], indent=2))
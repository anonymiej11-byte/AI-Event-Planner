# AI Event Planner: The Agent Trio

**Live demo:** https://web-production-01a65513.up.railway.app/

Built for the PromptWars x Syntax Squad challenge. Enter an **event type, date, budget and number of guests**, and three AI agents work as a team to produce a **schedule, a budget split and a checklist**. The plan is checked, sent back for fixes when something is wrong, and only delivered once it passes review.

## The problem

A single AI can draft an event plan quickly, but it may not catch its own mistakes: overspending, clashing timings, forgotten items, deadlines that have already passed. This project uses a team of agents with different jobs, plus hard checks in code, so mistakes are caught before the user sees the plan.

## How it works

```
User input (type, date, budget, guests)
        |
        v
  MASTERMIND  -- breaks the job into 3 steps: schedule, budget, checklist
        |
        v
  WORKHORSE   -- completes the 3 steps in parallel
        |
        v
  CODE CHECKS + DEVIL'S ADVOCATE  -- review the draft
        |
   problems found?  --yes-->  send back to WORKHORSE to fix (max 2 rounds)
        |
        no
        v
  Final plan + visible agent log
```

### The three agents

| Agent | Job | Output |
|---|---|---|
| **Mastermind** | Reads the event details and splits the task into one step per section, with short instructions that carry the key constraints (budget, guest count, event type, days left). | A list of steps |
| **Workhorse** | Completes each step. Runs the three sections in parallel for speed, and re-runs only the sections that were flagged when fixing. | Schedule, budget, checklist as JSON |
| **Devil's Advocate** | Reviews the full draft for material problems: unrealistic timings, forgotten essentials, schedule items with no budget line, things that don't fit the event type or guest count. Told not to nitpick and to report at most 4 issues. | Approved, or a list of issues by section |

### Code does the math, not the model

Language models are unreliable at arithmetic and date logic, so these checks run in plain Python on every draft, and their findings are fed to the Devil's Advocate and back to the Workhorse:

- **Budget:** line items must add up to the total budget (within 5% under, never over), and there must be at least 6 categories so every vendor or item in the schedule is funded.
- **Schedule:** no overlapping slots, and every slot must end after it starts.
- **Checklist deadlines:** the app computes the days remaining until the event. Every task stores `days_before_event` as a number, and code rejects any deadline that falls outside the time left. The page then shows the real calendar date for each task.

This is why the Devil's Advocate is told not to report totals, overlaps or deadlines: code handles those exactly, and the model focuses on judgement calls.

### Reliability

- JSON output mode, plus a parser that tolerates code fences and bare lists, and one automatic retry if the reply isn't valid JSON.
- Every model call has a timeout and up to 3 retries, so a slow or overloaded API call can't hang the app.
- The review loop is capped at 2 rounds so it can never run forever. If the limit is reached, the best version is delivered and clearly labelled.

## The interface

- Live **agent activity log**: issues the Devil's Advocate raised are shown in red, and the Workhorse's fixes in green.
- A **summary banner** with issues caught, review rounds, and how much of the budget is planned.
- Budget table with share bars, a dated checklist sorted earliest first, and a schedule sorted by time.
- Light and dark mode, example events in one click, and Print / Save as PDF.

## Tech stack

- **Python + Flask** backend, with background jobs and polling so the log updates live
- **Google Gemini API** (`google-genai`), default model `gemini-3.5-flash-lite`, set with the `GEMINI_MODEL` environment variable
- Plain **HTML / CSS / JavaScript** front end (no build step)
- Deployed on **Railway** with gunicorn

## Project structure

```
app.py               Flask server: /, /start, /status/<id>
agents.py            The three agents, the code checks, and the review loop
templates/index.html The user interface
requirements.txt     Python dependencies
Procfile             Start command for deployment
```

## Run it locally

```bash
git clone https://github.com/anonymiej11-byte/AI-Event-Planner.git
cd AI-Event-Planner
pip install -r requirements.txt
```

Create a file named `.env` in the project folder:

```
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=models/gemini-3.5-flash-lite
```

Then run:

```bash
python app.py
```

and open http://127.0.0.1:5000.

You can also run the agents without the web page: `python agents.py` prints the full agent conversation and the final plan in the terminal.

## Known limitations

- Prices in the budget are the model's estimates for the chosen currency and market. Treat them as a starting point, not quotes.
- Jobs are stored in memory, so a server restart clears running jobs. Fine for a demo, and a database would be the next step for production.
- The free Gemini tier has rate limits, so many people planning at the same moment may see retries or delays.

## What I would add next

- Let the user lock certain items (for example, a fixed venue price) before planning.
- Add a second reviewer focused only on vendor availability in peak seasons.
- Save and share plans through a link.

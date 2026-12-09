import os
os.environ.setdefault("GEMINI_API_KEY", "test-key")  # so importing agents works offline

from agents import check_plan, _tidy

EVENT = {"budget": 100000, "days_until_event": 10}


def good_plan():
    return {
        "budget": [{"category": f"c{i}", "amount": 14000} for i in range(6)]
                  + [{"category": "Contingency", "amount": 16000}],
        "schedule": [
            {"start": "09:00", "end": "10:00", "activity": "Setup"},
            {"start": "10:00", "end": "11:00", "activity": "Guests"},
        ],
        "checklist": [{"item": "Book venue", "days_before_event": 10, "priority": "high"}],
    }


def problems(plan):
    return " | ".join(i["problem"] for i in check_plan(EVENT, plan))


def test_good_plan_has_no_issues():
    assert check_plan(EVENT, good_plan()) == []


def test_over_budget_is_flagged():
    plan = good_plan()
    plan["budget"][0]["amount"] = 50000
    assert "exceeds" in problems(plan)


def test_under_allocated_budget_is_flagged():
    plan = good_plan()
    plan["budget"][-1]["amount"] = 1000
    assert "total only" in problems(plan)


def test_too_few_budget_categories_is_flagged():
    plan = good_plan()
    plan["budget"] = [{"category": "All", "amount": 100000}]
    assert "categories" in problems(plan)


def test_schedule_overlap_is_flagged():
    plan = good_plan()
    plan["schedule"][1]["start"] = "09:30"
    assert "overlaps" in problems(plan)


def test_slot_ending_before_start_is_flagged():
    plan = good_plan()
    plan["schedule"][0] = {"start": "10:00", "end": "09:00", "activity": "Setup"}
    assert "ends before it starts" in problems(plan)


def test_deadline_beyond_time_left_is_flagged():
    plan = good_plan()
    plan["checklist"][0]["days_before_event"] = 30
    assert "days remain" in problems(plan)


def test_tidy_sorts_schedule_and_checklist():
    plan = {
        "schedule": [{"start": "10:00", "end": "11:00", "activity": "b"},
                     {"start": "09:00", "end": "10:00", "activity": "a"}],
        "checklist": [{"item": "late", "days_before_event": 1},
                      {"item": "early", "days_before_event": 9}],
    }
    tidy = _tidy(plan)
    assert tidy["schedule"][0]["activity"] == "a"
    assert tidy["checklist"][0]["item"] == "early"
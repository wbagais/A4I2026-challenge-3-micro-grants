from dataclasses import replace

from core.proposal import propose
from core.render import ASK, FOOTER, NOTHING_TO_DECIDE, brief, finish, memo, suggested_question, verify
from test_proposal import _seller
from test_scoring import BAKERY, HUB, LEAF


def test_memo_is_short_and_asks_for_decision():
    text = memo(propose([BAKERY, HUB], budget_usd=50_000))
    assert text.startswith("**Proposal v1:** $25,000 of $50,000 in 1 grant(s)")
    assert "| **Bakery** | $25,000 | 4 | protects 3 buyers, 1 suppliers (1 fragile) |" in text
    assert "| Wholesaler | $0 | 0 | its failure would affect no other business |" in text
    assert "- Cascade via Bakery (modeled Supplies): Bakery → Cafe (0.12) → Catering (0.1)" in text
    assert "Runner-up: Wholesaler" in text and "Robust" in text and FOOTER in text
    assert "Broad reach" not in text
    assert "- Grant limits: $10,000 to $25,000 per business (placeholders, not program rules)" in text
    assert text.endswith(ASK)


def test_unfunded_hub_is_called_out():
    a, twin = _seller("a", "A", ["x", "y", "z"]), _seller("b", "Twin", ["x", "y", "z"])
    text = memo(propose([a, twin], budget_usd=100_000))
    assert "- Broad reach, not funded: Twin reaches 3 but its exposure overlaps" in text


def test_data_gaps_fold_into_one_line():
    others = [replace(LEAF, business_id=str(i), name=f"S{i}") for i in range(3)]
    text = memo(propose([BAKERY, *others], budget_usd=50_000))
    gap_lines = [line for line in text.splitlines() if "Data gaps" in line]
    sba = "no SBA record (distress unknown, not zero) for 3 of 4 applicants"
    tract = "no tract data (need counted as 0) for 3 of 4 applicants"
    assert gap_lines == [f"- Data gaps: {sba}; {tract}"]


def test_verify_accepts_exact_names_and_amounts():
    p = propose([BAKERY, HUB], budget_usd=50_000)
    assert verify("Fund **Bakery**: $25,000 of $50,000 ($25,000 left), limits $10,000 to $25,000.", p) == []


def test_verify_flags_wrong_missing_and_invented_amounts():
    p = propose([BAKERY, HUB], budget_usd=50_000)
    assert verify("Fund Bakery: $26,000.", p) == ["missing amount for Bakery", "unknown amount $26,000"]
    assert verify("Fund it: $25,000", p) == ["missing grant Bakery"]
    assert "unknown amount $50" in verify("Bakery $25,000, about $50k", p)


def test_brief_has_display_amounts_and_no_scores():
    b = brief(propose([BAKERY, HUB], budget_usd=50_000))
    assert b["grants"][0]["amount"] == "$25,000" and b["unallocated"] == "$25,000"
    assert b["grants"][0]["cascade_example"] == "Bakery → Cafe → Catering"
    assert "score" not in str(b)
    assert (
        b["grant_limits"]["who_set_them"]
        == "$10,000 to $25,000 per business (placeholders, not program rules)"
    )


def test_suggestion_names_a_broad_reach_unfunded_business():
    big = _seller("big", "Big Overlap", ["a", "b", "c", "d", "e"], intensity=0.05)
    p = propose([BAKERY, big], budget_usd=25_000)  # one grant only: Big Overlap goes unfunded
    assert [r["name"] for r in p.ranking if not r["amount_usd"]] == ["Big Overlap"]
    assert (
        suggested_question(p) == 'Want to know why a business wasn\'t funded? Try: *"Why not Big Overlap?"*'
    )


def test_suggestion_falls_back_to_runner_up_and_sits_above_the_decision_line():
    p = propose([BAKERY, HUB], budget_usd=50_000)  # Wholesaler exposes nothing, but is runner-up
    question = suggested_question(p)
    assert "Why not Wholesaler?" in question
    text = finish(memo(p), p)
    assert text.endswith(f"{question}\n\n{ASK}")
    assert finish(text, p) == text  # added once only


def test_no_suggestion_when_everyone_is_funded():
    p = propose([BAKERY], budget_usd=50_000)
    assert suggested_question(p) is None and finish("memo", p) == "memo"


def test_nothing_funded_asks_what_to_change_not_for_a_decision():
    p = propose([BAKERY], budget_usd=5_000)  # below the minimum grant: no one is funded
    text = finish(memo(p), p)
    assert text.endswith(NOTHING_TO_DECIDE) and ASK not in text
    assert p.runner_up is None and "Robust" not in text
    assert all(
        r["note"] == "the $5,000 budget is below the $10,000 minimum grant"
        for r in p.ranking
        if r["reach"] >= 0.05
    )
    assert verify(text, p) == []  # the note's dollar figures are budget and limit: allowed

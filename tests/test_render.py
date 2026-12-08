from dataclasses import replace

from core.proposal import propose
from core.render import FOOTER, memo
from test_proposal import _seller
from test_scoring import BAKERY, HUB, LEAF


def test_memo_is_short_and_asks_for_decision():
    text = memo(propose([BAKERY, HUB], budget_usd=50_000))
    assert text.startswith("**Proposal v1:** $25,000 of $50,000 in 1 grant(s)")
    assert "| **Bakery** | $25,000 | 4 | protects 3 buyers, 1 suppliers (1 fragile) |" in text
    assert "| Wholesaler | $0 | 0 | exposes too little (reach 0 < 0.05) |" in text
    assert "- Cascade via Bakery (modeled Supplies): Bakery → Cafe (0.12) → Catering (0.1)" in text
    assert "Runner-up: Wholesaler" in text and "Robust" in text and FOOTER in text
    assert "Broad reach" not in text
    assert text.endswith("Accept or decline? If you decline, tell me what to change.")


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

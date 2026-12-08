from scoring import Applicant, Path, recommend, score

BAKERY = Applicant(
    business_id="A",
    name="Bakery",
    paths=(
        Path("downstream", "cafe", (0.12,)),
        Path("downstream", "deli", (0.08,)),
        Path("downstream", "catering", (0.12, 0.10)),
        Path("upstream", "mill", (0.20,)),
    ),
    fragile_ids=frozenset({"deli"}),
    charged_off=False,
    poverty_rate=0.22,
)
HUB = Applicant(
    business_id="B",
    name="Wholesaler",
    paths=tuple(Path("downstream", f"buyer{i}", (0.005,)) for i in range(40)),
    charged_off=False,
    poverty_rate=0.10,
)
LEAF = Applicant(business_id="C", name="Salon", paths=())


def test_plan_example():
    assert score(BAKERY)["score"] == 0.4782
    assert score(HUB)["score"] == 0.22


def test_bakery_beats_hub():
    result = recommend([HUB, BAKERY], budget_usd=50_000)
    assert result["recommended"] == {"business_id": "A", "name": "Bakery", "amount_usd": 25_000}
    assert result["runner_up"]["business_id"] == "B"
    assert "downstream reach" in result["runner_up"]["why_not"]
    assert not result["refuse"]


def test_strongest_path_counts_once():
    twice = Applicant("D", "Twice", (Path("downstream", "x", (0.1,)), Path("downstream", "x", (0.5, 0.5))))
    assert score(twice)["downstream"] == 0.25


def test_leaf_is_refused():
    result = recommend([LEAF], budget_usd=50_000)
    assert result["refuse"] and result["recommended"] is None


def test_close_scores_are_refused():
    result = recommend([BAKERY, BAKERY], budget_usd=50_000)
    assert result["refuse"]


def test_amount_capped_by_budget():
    assert recommend([BAKERY], budget_usd=8_000)["recommended"]["amount_usd"] == 8_000


def test_missing_data_listed():
    assumptions = recommend([LEAF], budget_usd=50_000)["assumptions"]
    assert "No tract data for Salon: need counted as 0" in assumptions

from core.scoring import Applicant, Path, score, strongest_paths

BAKERY = Applicant(
    business_id="A",
    name="Bakery",
    paths=(
        Path("downstream", "cafe", (0.12,), ("A", "cafe"), ("Bakery", "Cafe")),
        Path("downstream", "deli", (0.08,), ("A", "deli"), ("Bakery", "Deli")),
        Path(
            "downstream", "catering", (0.12, 0.10), ("A", "cafe", "catering"), ("Bakery", "Cafe", "Catering")
        ),
        Path("upstream", "mill", (0.20,), ("mill", "A"), ("Mill", "Bakery")),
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


def test_weak_hub_links_are_not_exposure():
    assert score(HUB)["exposed"] == 0 and score(HUB)["score"] == 0


def test_strongest_path_counts_once():
    twice = Applicant("D", "Twice", (Path("downstream", "x", (0.1,)), Path("downstream", "x", (0.5, 0.5))))
    assert score(twice)["downstream"] == 0.25
    assert len(strongest_paths(twice)) == 1


def test_covered_businesses_are_skipped():
    s = score(BAKERY, covered=frozenset({"cafe", "mill"}))
    assert s["exposed"] == 2 and s["upstream"] == 0

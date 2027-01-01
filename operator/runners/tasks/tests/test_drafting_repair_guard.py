"""The firm authors a drafting task's repair budget, and never a non-positive one.

Every name, number and sentence is invented (Example / Exampletown).
"""

from __future__ import annotations

from tasks.drafting import firm as firm_mod


def test_the_firm_may_author_the_repair_budget_and_never_a_non_positive_one(tmp_path):
    import yaml
    from drafting_testkit import make_inputs

    made = []

    def problems(**budget):
        made.append(1)
        root = make_inputs(tmp_path / f"firm{len(made)}")
        data = yaml.safe_load((root / "drafting-firm.yaml").read_text())
        data["budget"].update(budget)
        return firm_mod.validate(data)

    assert problems(repair_rounds=4, repair_cap_usd=6.0) == []
    assert {"budget.repair_rounds: must be > 0", "budget.repair_cap_usd: must be > 0"} <= set(
        problems(repair_rounds=0, repair_cap_usd=-1)
    )
    assert "budget.repair_rounds: a whole number" in problems(repair_rounds=2.5)

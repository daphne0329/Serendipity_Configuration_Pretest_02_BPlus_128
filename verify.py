"""Offline release self-check. No network, web app or database required."""

import csv
from collections import Counter
import itertools
from pathlib import Path
import json
from materials import Catalog, CODES, GROUPS, ORDERS, ordered, selected


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    root = Path(__file__).parent
    cat = Catalog()
    with (root / "qualtrics_fields.tsv").open(encoding="utf8") as f:
        fields = list(csv.DictReader(f, delimiter="\t"))
    plan = json.loads((root / "qualtrics_plan.json").read_text("utf8"))["stages"]
    assert len(fields) == 57 and len(plan) == 3
    assert {x["JSON_Field"]: x["Qualtrics_Field"] for x in fields} == plan[1][
        "response_map"
    ]
    assert plan[0]["response_map"] == {
        **plan[1]["response_map"],
        "Assignment_ID": "Precheck_ID",
    }
    checks = 0
    for a, b in itertools.permutations(CODES, 2):
        p = a + b
        for g in GROUPS:
            load = Counter()
            for n in range(8):
                ids = cat.choose(p, g, load)
                response = cat.payload(p, ids, "0" * 64)
                assert list(response) == [x["JSON_Field"] for x in fields]
                assert all(
                    isinstance(
                        response[x["JSON_Field"]],
                        int if x["JSON_Value_Type"] == "Number" else str,
                    )
                    for x in fields
                )
                six = selected(ids, g)
                load.update(six)
                assert len(set(six)) == 6
                if n == 0:
                    for code in ORDERS:
                        assert set(ordered(ids, g, code)) == set(six)
                        checks += 1
                for c, pool in enumerate(cat.buckets(p)):
                    freq = [load[i] for i in pool]
                    assert max(freq) - min(freq) <= 1
            base = cat.buckets(p)[0]
            below = Counter({i: 2 for i in base})
            below[base[0]] = 0
            assert base[0] in selected(cat.choose(p, g, below), g)
            assert base[0] in selected(cat.choose(p, g, Counter(), below), g)
            assert base[0] in selected(cat.choose(p, g, Counter(), Counter(), below), g)
            # The primary stratum wins over conflicting global history.
            hot = Counter({base[0]: 30})
            assert base[0] in selected(cat.choose(p, g, below, hot), g)
    assert checks == 1440
    print(
        "PASS 128 articles, 57 fields, 1440 profile/group/position combinations, balance and catch-up checks."
    )


if __name__ == "__main__":
    main()

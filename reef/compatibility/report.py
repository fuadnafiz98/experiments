"""Print how many cases and API map rows are recorded per area: python -m compatibility.report."""

from collections import Counter

from .record import CLASSIFICATIONS, load_manifest, map_statuses, rows_of


def main():
    cases, pending = load_manifest()
    counts = Counter((case["area"], case["classification"]) for case in cases)
    areas = list(dict.fromkeys(case["area"] for case in cases))
    print(f"{'Area':<24}" + "".join(f"{name:>9}" for name in (*CLASSIFICATIONS, "total")))
    for area in areas:
        numbers = [counts[area, name] for name in CLASSIFICATIONS]
        print(f"{area:<24}" + "".join(f"{number:>9}" for number in (*numbers, sum(numbers))))
    totals = [sum(counts[area, name] for area in areas) for name in CLASSIFICATIONS]
    print(f"{'Total':<24}" + "".join(f"{number:>9}" for number in (*totals, sum(totals))))
    statuses = map_statuses()
    shown = Counter(statuses[row] for row in {row for case in cases for row in rows_of(case)})
    recorded = Counter(statuses.values())
    for name in CLASSIFICATIONS:
        print(f"API map rows marked {name}: {shown[name]} of {recorded[name]} have a case")
    print(f"Expected after round 1: {', '.join(sorted(pending)) or 'none'}")


if __name__ == "__main__":
    main()

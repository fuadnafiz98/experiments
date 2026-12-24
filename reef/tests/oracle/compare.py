"""Diff an engine response against an oracle result, tolerating only ambiguous float ties."""

from collections import Counter

REL_TOL = 1e-9
# What was compared, and how often an ambiguous tie let another document of equal score pass.
tally = Counter()


def close(a, b):
    # Oracle distances are exact rationals rounded once; the engine accumulates float64 sums, so
    # a few ulps of drift are expected and anything beyond 1e-9 relative is a real difference.
    return abs(a - b) <= REL_TOL * max(1.0, abs(a), abs(b))


def _values_equal(want, got):
    if isinstance(want, list) and isinstance(got, list):
        return len(want) == len(got) and all(map(_values_equal, want, got))
    if isinstance(want, float) or isinstance(got, float):
        return isinstance(got, (int, float)) and close(want, got)
    return want == got and type(want) is type(got)


def _fuzzy(ranked, index):
    """True when another candidate scores within tolerance but via different arithmetic."""
    _, score, tie = ranked[index]
    for step in (-1, 1):
        other = index + step
        while 0 <= other < len(ranked) and close(ranked[other][1], score):
            if ranked[other][2] != tie:
                return True
            other += step
    return False


def undecided(expected):
    """Whether rounding may order the documents of an answer in more than one way."""
    return expected.get("order", "attribute") != "attribute" and any(
        _fuzzy(expected["ranked"], index) for index in range(len(expected["ranked"]))
    )


def compare_ranked(expected, rows):
    problems = []
    actual = [(row["id"], row.get("$dist")) for row in rows]
    page = expected["page"]
    if len(actual) != len(page):
        problems.append(f"expected {len(page)} rows, got {len(actual)}")
    ids = [key for key, _ in actual]
    if len(set(ids)) != len(ids):
        problems.append(f"duplicate ids {ids}")
    tally["rows"] += len(actual)
    for name, values in expected.get("computed", {}).items():
        for row in rows:
            want, got = values.get(row["id"]), row.get(name)
            if (want is None) != (got is None) or want is not None and not close(want, got):
                problems.append(f"id {row['id']}: {name} {got} != expected {want}")
    if expected["order"] == "attribute" or expected["per"] is not None:
        if expected["order"] != "attribute" and ids != [entry[0] for entry in page]:
            if undecided(expected):
                # Which of two equal scores comes first decides which the limit of a group keeps.
                tally["undecided by an ambiguous tie"] += 1
                return problems
        if ids != [entry[0] for entry in page]:
            problems.append(f"ids {ids} != expected {[entry[0] for entry in page]}")
        if expected["order"] == "attribute" and any(score is not None for _, score in actual):
            problems.append("attribute order must not return $dist")
        for (key, got), entry in zip(actual, page):
            if expected["order"] != "attribute" and key == entry[0] and not close(got, entry[1]):
                problems.append(f"id {key}: $dist {got} != expected {entry[1]}")
        return problems
    position = {entry[0]: index for index, entry in enumerate(expected["ranked"])}
    for slot, ((key, got), entry) in enumerate(zip(actual, page)):
        index = expected["offset"] + slot
        if key not in position:
            problems.append(f"slot {slot}: id {key} is not a candidate")
            continue
        mine = expected["ranked"][position[key]]
        if got is None or not close(got, mine[1]):
            problems.append(f"slot {slot}: id {key} $dist {got} != expected {mine[1]}")
        if _fuzzy(expected["ranked"], index):
            if not close(mine[1], entry[1]):
                problems.append(
                    f"slot {slot}: id {key} ({mine[1]}) outranks expected id {entry[0]} ({entry[1]})"
                )
            elif key != entry[0]:
                tally["ambiguous ties"] += 1
        elif key != entry[0]:
            problems.append(f"slot {slot}: id {key} != expected {entry[0]} (score {entry[1]})")
    return problems


def compare_groups(want, got):
    if len(want) != len(got):
        return [f"expected {len(want)} groups, got {len(got)}: {got}"]
    tally["groups"] += len(got)
    problems = []
    for index, (a, b) in enumerate(zip(want, got)):
        if a.keys() != b.keys() or not all(_values_equal(a[k], b[k]) for k in a):
            problems.append(f"group {index}: expected {a}, got {b}")
    return problems


def compare(expected, result):
    if "aggregations" in expected:
        return compare_groups([expected["aggregations"]], [result.get("aggregations")])
    if "aggregation_groups" in expected:
        return compare_groups(expected["aggregation_groups"], result.get("aggregation_groups", []))
    if "results" in expected:
        if len(result.get("results", ())) != len(expected["results"]):
            return [f"expected {len(expected['results'])} results, got {result}"]
        return [
            f"result {index}: {problem}"
            for index, (want, got) in enumerate(zip(expected["results"], result["results"]))
            for problem in compare(want, got)
        ]
    return compare_ranked(expected, result.get("rows", []))

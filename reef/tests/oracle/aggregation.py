"""Count, Sum, Avg, Min and Max over plain documents, optionally grouped."""

import math
from fractions import Fraction
from itertools import product


def aggregate(docs, spec):
    """Nulls are ignored; Sum of nothing is 0 and Avg/Min/Max of nothing are omitted."""
    result = {}
    for label, (op, *args) in spec.items():
        if op == "Count":
            result[label] = len(docs)
            continue
        values = [doc[args[0]] for doc in docs if doc.get(args[0]) is not None]
        if op == "Sum":
            exact = all(type(v) is int for v in values)
            result[label] = sum(values) if exact else math.fsum(values)
        elif not values:
            continue
        elif op == "Avg":
            result[label] = float(sum(map(Fraction, values)) / len(values))
        elif op == "Min":
            result[label] = min(values)
        elif op == "Max":
            result[label] = max(values)
        else:
            raise NotImplementedError(op)
    return result


def group_aggregate(docs, spec, group_by, *, limit=10_000, offset=0):
    """Groups sorted by key, nulls first; ForEachUnique puts a document in one group per distinct
    element (none for an empty array, the null group for a missing array)."""
    fields = []
    for entry in group_by:
        if isinstance(entry, str):
            fields.append((entry, entry, False))
        else:
            ((alias, (_, attribute)),) = entry.items()
            fields.append((alias, attribute, True))
    groups = {}
    for doc in docs:
        choices = []
        for _, attribute, explode in fields:
            value = doc.get(attribute)
            if explode and value is not None:
                choices.append(sorted(set(value)))
            else:
                choices.append([value])
        for key in product(*choices):
            groups.setdefault(key, []).append(doc)
    ordered = sorted(groups, key=lambda key: [(value is not None, value) for value in key])
    return [
        {alias: value for (alias, _, _), value in zip(fields, key)} | aggregate(groups[key], spec)
        for key in ordered[offset : offset + limit]
    ]

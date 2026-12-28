"""Preserve all measured gaps in a prioritized single-instance work list."""

import csv

from docs.audit.report import out, write

with (out / "ledger.tsv").open() as f:
    rows = {r["id"]: r for r in csv.DictReader(f, delimiter="\t")}
gaps = {k for k, r in rows.items() if r["audit"] in ("partial", "missing")}
queue = []


def group(level, issue, items):
    for k in items.split():
        gaps.remove(k)
        queue.append(
            (
                len(queue) + 1,
                level,
                issue,
                k,
                rows[k]["item"],
                rows[k]["audit"],
                rows[k]["source"],
                rows[k]["case"] or "-",
            )
        )


group("large", "ANN candidate selection, tuning and sampled recall", "V5 A114 V6 F106")
group(
    "large",
    "Token boundaries, Unicode versions, stopwords, folding and highlights",
    "T77 T91 T93 T98 T99 T135 T137 K59",
)
group(
    "large",
    "Default encryption, local rotation and key lifecycle",
    "A163 A184 A172 A173 W113 W114 W116 D26 A165 K11",
)
group("small at proxy", "Transport encryption at deployment boundary", "A183")
group("medium", "Backpressure, admission and queue times", "Q95 A112 A67 A69 A71")
group("medium", "Retry signals, provider failures and deadlines", "A42 A43 A60 A76 A77 D89")
group("medium", "Recall endpoint selection, embedding syntax and limits", "V38 V43 V46 V52 V53")
group("large", "Embedding precision, preprocessing and context handling", "D58 D123 D125 D127")
group(
    "large",
    "Operator-supplied providers and one external reranker per process",
    "W106 Q18 Q19 Q20 Q98 Q99 Q217 T156 T157 V8 S90 D55 D142 D155 A243 A245 A251 A258 K41 "
    + " ".join(f"D{i}" for i in [*range(94, 120), *range(156, 162)]),
)
group(
    "large", "Sparse, token-sequence, late interaction and encrypted query plans", "S49 V26 S87 A171 F98"
)
group("large", "Branch scaling and sharded namespace behavior", "D3 D5 W89 Q206 V88 V95")
group(
    "medium",
    "Schema and expression validation, unsupported combinations",
    "W42 Q9 Q101 F13 S46 S50 S105 S114 D146 K54 K56",
)
group("small", "Async copy field checks and completion payload", "W160 W172")
group("medium", "Metadata, pagination and SDK schema fidelity", "S171 S193 S194 S208 K26 K28 K32 K74")
group(
    "medium",
    "Cache estimates, scan counts, byte and token accounting",
    "Q133 Q134 Q137 Q140 A108 S37 W137 W138 W180 D70 D71",
)
group("medium", "Explain plans and restrictions", "Q182 Q184 Q185 Q187 Q188")
group("small", "Local pinning status and requested capacity", "S168 S169 K29")
group(
    "small",
    "Returned IDs and copy permissions. Preserve settled filter and conditional restrictions",
    "W5 W159 A6",
)
group(
    "small",
    "Error wording, envelope, compression and oversized status",
    "S139 D76 D77 D78 A19 A20 A21 A40 A41 A45 A51 A54 A55 A56 A58 A63",
)
group("unknown", "Example BM25 scores. No hosted scoring oracle", "A152")
group("medium", "Deprecated historical routes", "A337")
assert not gaps, gaps
write("priorities.tsv", "order effort cause id item status evidence case", queue)

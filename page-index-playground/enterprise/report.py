"""Write a paired holdout report with evidence, accuracy, and batch performance."""
import argparse
import gzip
import json
from pathlib import Path
from statistics import median, mean

from .cli import METHODS, paired_case_ids
from .export import export

LABELS={
    "tree":"PageIndex sections","dense":"Dense vector","hybrid":"Hybrid multi-hop",
    "hybrid-scoped":"Hybrid with matching scope",
}
def average(values):
    values=list(values)
    return mean(values) if values else None

def percent(value):
    return "—" if value is None else f"{value:.1%}"

def write_report(run_dir, output, masked_before=None, masked_after=None, citation_control=None, citation_chain=None):
    rows=export(run_dir)
    output.mkdir(exist_ok=True,parents=True)
    by_model={}
    for row in rows:
        by_model.setdefault(row["model"],[]).append(row)
    lines=[
        "# Document RAG benchmark",
        "",
        "240 questions on 210 synthetic files across 30 accounts, with a 192-question account-level holdout. The test corpus includes PDFs, XLSX workbooks and CSV registers. Questions share eight templates across four domains.",
        "",
        "## Held-out answer quality",
        "",
        "Each model is compared on the common set of held-out cases where all four retrieval lanes returned a usable answer. Evidence recall is over all held-out answerable retrieval cases. Batch time is the median for successful requests that produced held-out answers.",
        "",
        "| Model | Method | Completed / 192 | Correct on paired cases | Correct with all required citations on paired cases | Evidence recall | Median provider batch time |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    batches={r["generation"]["response_id"]:r["generation"] for r in rows if "generation" in r}
    cost=sum(batch["cost"] or 0 for batch in batches.values())
    lines.insert(4,f"Completed {sum('answer' in row for row in rows):,} of {len(rows):,} model/method/case combinations. The provider reported ${cost:.2f} on successful recorded requests.")
    lines.insert(5,"")
    paired={}
    for model, records in sorted(by_model.items()):
        held=[r for r in records if r["split"]=="holdout"]
        complete=[r for r in held if "answer" in r]
        valid_ids={method:{r["id"] for r in complete if r["method"]==method} for method in METHODS}
        common=paired_case_ids({method:[r for r in held if r["method"]==method] for method in METHODS})
        paired[model]={"count":len(common),"methods":{}}
        for method in METHODS:
            lane=[r for r in held if r["method"]==method]
            eligible=[r for r in lane if r["id"] in common]
            good=[r for r in eligible if r["correct"]]
            grounded=[r for r in eligible if r["grounded"]]
            batches={r["generation"]["response_id"]:r["generation"] for r in complete if r["method"]==method}
            seconds=median(batch["seconds"] for batch in batches.values()) if batches else None
            recall=average(r["recall"] for r in lane if r["recall"] is not None)
            families={}
            for family in sorted({r["family"] for r in eligible}):
                group=[r for r in eligible if r["family"]==family]
                families[family]={"total":len(group),"correct":sum(r["correct"] for r in group),
                                  "grounded":sum(r["grounded"] for r in group)}
            paired[model]["methods"][method]=dict(correct=len(good),grounded=len(grounded),completed=len(valid_ids[method]),
                                                 recall=recall,median_batch_seconds=seconds,families=families)
            latency=f"{seconds:.1f} s" if seconds is not None else "—"
            lines.append(f"| {model} | {LABELS[method]} | {len(valid_ids[method])}/192 | {len(good)}/{len(common)} | {len(grounded)}/{len(common)} | {percent(recall)} | {latency} |")
    lines+=["","## Complex credit calculations","",
            "| Model | PageIndex sections | Dense vector | Hybrid multi-hop | Hybrid with matching scope |",
            "| --- | ---: | ---: | ---: | ---: |"]
    for model, result in paired.items():
        scores=[]
        for method in METHODS:
            stats=result["methods"][method]["families"].get("calculation",{"correct":0,"total":0})
            scores.append(f"{stats['correct']}/{stats['total']}")
        lines.append(f"| {model} | "+" | ".join(scores)+" |")
    lines+=["","## Filename sensitivity","",
            "The same 192 held-out questions were retrieved with generated filenames replaced by anonymous names. These are retrieval-only runs. The content-routing fallback uses rare terms in headings or early text when filenames give no usable document scope. That fallback is available to both scoped lanes.",
            "","| Method | Named files | Anonymous filenames, filename routing only | Anonymous filenames, with text fallback |",
            "| --- | ---: | ---: | ---: |"]
    def read_rows(path):
        return json.loads(path.read_text()) if path and path.exists() else []
    orig=read_rows(run_dir/"retrieval.json")
    before=read_rows(masked_before)
    after=read_rows(masked_after)
    for method in METHODS:
        scores=[average(r["recall"] for r in source if r["method"]==method and r["split"]=="holdout" and r["recall"] is not None)
                for source in (orig,before,after)]
        lines.append(f"| {LABELS[method]} | "+" | ".join(map(percent,scores))+" |")
    citation_runs={}
    if citation_control and citation_chain:
        for label,path in (("control",citation_control),("chain",citation_chain)):
            citation_runs[label]=[json.loads(line) for line in (path/"runs.jsonl").read_text().splitlines()]
        lines+=["","## Citation-chain follow-up","",
                "The 24 held-out credit calculations were rerun with the original prompt and a prompt requesting one citation for each join, using batches of six for both. The table uses cases completed under both prompts for each model and lane.",
                "","| Model | Method | Correct, control → chain | Correct with all required citations, control → chain |",
                "| --- | --- | ---: | ---: |"]
        for model in paired:
            for method in ("tree","hybrid-scoped"):
                responses=[{r["id"]:r for r in citation_runs[variant] if r["model"]==model and r["method"]==method and "answer" in r}
                           for variant in ("control","chain")]
                common=responses[0].keys() & responses[1].keys()
                correct=[sum(rs[i]["correct"] for i in common) for rs in responses]
                grounded=[sum(rs[i]["grounded"] for i in common) for rs in responses]
                lines.append(f"| {model} | {LABELS[method]} | {correct[0]}/{len(common)} → {correct[1]}/{len(common)} | {grounded[0]}/{len(common)} → {grounded[1]}/{len(common)} |")
    lines+=["","## Limits","",
            "This suite measures a custom local RAG pipeline built on PageIndex Markdown sections. It includes a strong hybrid control with the same routing and source diversity. The two scoped lanes share the metadata routing and source-diversity policy. Their comparison controls for those factors. Similar results between the scope-matched lanes are evidence that routing accounts for much of the observed gain on this corpus.",
            "",
            "Files are synthetic, account-level held-out cases reuse the same templates, and OpenRouter responses are stochastic. Batch times include network and provider time. Missing responses were retried in smaller batches, so batch time and answer quality can depend on serving behavior. Use single-question load tests for production latency. The benchmark does not cover scanned images, complex visual layouts, formulas without stored values, or production access controls."]
    (output/"page-index-workbench-report.md").write_text("\n".join(lines)+"\n")
    with gzip.open(output/"page-index-workbench-results.json.gz","wt",encoding="utf-8") as file:
        json.dump({"paired_holdout":paired,"runs":rows,"citation_trials":citation_runs,"retrieval":{"named":orig,"anonymous_before":before,"anonymous_after":after}},file,ensure_ascii=False)
    print(json.dumps({model:dict(paired=r["count"],methods={m:{k:x[k] for k in ("correct","grounded","completed","recall")}
                   for m,x in r["methods"].items()}) for model,r in paired.items()},indent=2))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory",type=Path)
    parser.add_argument("output_directory",type=Path)
    parser.add_argument("--masked-before",type=Path)
    parser.add_argument("--masked-after",type=Path)
    parser.add_argument("--citation-control",type=Path)
    parser.add_argument("--citation-chain",type=Path)
    args=parser.parse_args()
    write_report(args.run_directory,args.output_directory,args.masked_before,args.masked_after,args.citation_control,args.citation_chain)

"""Run ETL, comparison, and resumable benchmark commands."""
import argparse
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import mean

from .answer import FREE_MODELS, answer_batch, checked_answer
from .store import Search, build, evidence

METHODS=("tree","dense","hybrid","hybrid-scoped")
RUN_VERSION=1

def identity(case,method,model):
    return f"{model}|{method}|{case['id']}"

def grade(case, context, answer=None):
    gold={tuple(item) for item in case["gold"]}
    retrieved={(item["source"],item["locator"]) for item in context}
    metrics={"recall":len(retrieved&gold)/len(gold) if gold else None}
    if answer is None: return metrics
    value=answer["value"].strip().lower()
    value=re.sub(r"^\$|,|%$|\.0+$","",value)
    correct=value==case["expected"].lower()
    cites={item["id"] for item in context if (item["source"],item["locator"]) in gold and item["id"] in answer["citations"]}
    cited={(item["source"],item["locator"]) for item in context if item["id"] in cites}
    return metrics|{"correct":correct,"grounded":correct and (gold <= cited if gold else not answer["citations"])}

def write_output(path,obj):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+"\n")
    tmp.replace(path)

def evaluate(args):
    store=Search(args.index,args.cache)
    cases=json.loads(args.cases.read_text())
    ids=[case.get("id","") for case in cases]
    if len(set(ids))!=len(ids) or any(not re.fullmatch(r"[a-z0-9-]{1,80}",case_id) for case_id in ids):
        raise ValueError("Benchmark case IDs must be unique lowercase labels with letters, digits, or hyphens.")
    if args.split!="all": cases=[case for case in cases if case["split"]==args.split]
    if args.family: cases=[case for case in cases if case["family"]==args.family]
    if args.limit: cases=cases[:args.limit]
    if not cases: raise ValueError("No benchmark cases match these filters.")
    store.embed([c["question"] for c in cases])
    contexts={}
    for c in cases:
        for method in args.methods:
            t=time.perf_counter()
            context=evidence(store.rank(c["question"],method,k=10))
            contexts[(c["id"],method)]=(context,round((time.perf_counter()-t)*1000,3))
    args.output.mkdir(exist_ok=True,parents=True)
    metadata={"version":RUN_VERSION,"snapshot":(args.index/"current").read_text().strip(),
              "cases":hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),"batch_size":args.batch_size}
    if args.citation_chain: metadata["citation_chain"]=True
    manifest=args.output/"manifest.json"
    if manifest.exists() and json.loads(manifest.read_text())!=metadata:
        raise ValueError("Output directory has a different benchmark configuration. Choose a new directory.")
    write_output(manifest,metadata)
    retrieval=[{"id":c["id"],"split":c["split"],"family":c["family"],"method":method,
                "retrieval_ms":contexts[(c["id"],method)][1],**grade(c,contexts[(c["id"],method)][0])}
               for c in cases for method in args.methods]
    write_output(args.output/"retrieval.json",retrieval)
    if args.retrieval_only:
        print(json.dumps({method:round(mean(r["recall"] for r in retrieval if r["method"]==method and r["recall"] is not None),4) for method in args.methods}))
        return
    journal=args.output/"runs.jsonl"
    cached={}
    if journal.exists():
        for line in journal.read_text().splitlines():
            try:
                row=json.loads(line)
            except json.JSONDecodeError:
                continue
            cached[row["key"]]=row
    tasks=[]
    # Interleave lanes so provider limits affect both comparisons.
    for i in range(0,len(cases),args.batch_size):
        for model in args.models:
            for method in args.methods:
                pending=[c for c in cases[i:i+args.batch_size] if "answer" not in cached.get(identity(c,method,model),{})]
                size=args.retry_batch_size or args.batch_size
                for j in range(0,len(pending),size):
                    tasks.append((model,method,pending[j:j+size]))

    def predict(task):
        model,method,group=task
        items=[{"id":c["id"],"question":c["question"],"evidence":contexts[(c["id"],method)][0]} for c in group]
        try:
            outputs,usage=answer_batch(items,model,citation_chain=args.citation_chain)
            answers={r.get("id"):r for r in outputs if isinstance(r,dict)}
            problem="No valid answer for this case in the model response."
        except (ValueError,RuntimeError) as error:
            answers,usage,problem={},None,str(error)
        result=[]
        for c in group:
            context,elapsed=contexts[(c["id"],method)]
            row={"key":identity(c,method,model),"id":c["id"],"method":method,"model":model,"context":context,
                 "question":c["question"],"expected":c["expected"],"gold":c["gold"],"family":c["family"],"domain":c["domain"],"split":c["split"],
                 "retrieval_ms":elapsed,**grade(c,context)}
            if c["id"] in answers and answers[c["id"]].get("value") is not None:
                answer=checked_answer(answers[c["id"]],context)
                row.update(answer=answer,**grade(c,context,answer),generation=usage)
            else:
                row["error"]=problem
            result.append(row)
        return result

    from itertools import islice
    iterator=iter(tasks)
    with ThreadPoolExecutor(args.workers) as pool, journal.open("a",encoding="utf-8") as file:
        while wave:=list(islice(iterator,args.workers)):
            for f in as_completed([pool.submit(predict,task) for task in wave]):
                rows=f.result()
                for row in rows:
                    file.write(json.dumps(row,ensure_ascii=False)+"\n")
                    cached[row["key"]]=row
                file.flush()
                print(rows[0]["model"],rows[0]["method"],sum("answer" in r for r in rows),"/",len(rows),flush=True)
    report(args.output,list(cached.values()),len(cases))

def paired_case_ids(lanes):
    completed = [{row["id"] for row in rows if "answer" in row} for rows in lanes.values()]
    return set.intersection(*completed) if completed else set()


def report(output, rows, requested=None):
    models = {}
    for row in rows:
        models.setdefault(row["model"], {}).setdefault(row["method"], []).append(row)
    metrics = []
    for model, lanes in sorted(models.items()):
        for split in ("all", "holdout", "dev"):
            subsets = {
                method: [row for row in lanes[method] if split == "all" or row["split"] == split]
                for method in METHODS if method in lanes
            }
            common = paired_case_ids(subsets) if len(subsets) > 1 else set()
            for method, subset in subsets.items():
                valid = [row for row in subset if "answer" in row]
                paired = [row for row in valid if row["id"] in common]
                recall = [row["recall"] for row in subset if row["recall"] is not None]
                metrics.append({
                    "model": model, "method": method, "split": split,
                    "completed": len(valid), "attempted": len(subset),
                    "correct": sum(row["correct"] for row in valid),
                    "grounded": sum(row["grounded"] for row in valid),
                    "paired": {
                        "count": len(paired),
                        "correct": sum(row["correct"] for row in paired),
                        "grounded": sum(row["grounded"] for row in paired),
                    },
                    "recall": round(mean(recall), 4) if recall else None,
                    "families": {
                        family: {
                            "completed": sum(row["family"] == family for row in valid),
                            "correct": sum(row["correct"] for row in valid if row["family"] == family),
                        }
                        for family in sorted({row["family"] for row in subset})
                    },
                })
    write_output(output / "summary.json", dict(requested_cases=requested, metrics=metrics))
    print(json.dumps(metrics), flush=True)


def ask(args):
    q=args.question.strip()
    if not q: raise ValueError("Question is empty.")
    store=Search(args.index,args.cache)
    contexts={method:evidence(store.rank(q,method)) for method in args.methods}
    def generate(method):
        context=contexts[method]
        result={"context":context}
        if args.model:
            item={"id":"ask","question":q,"evidence":context}
            try:
                rows,usage=answer_batch([item],args.model,citation_chain=args.citation_chain)
                result.update(answer=checked_answer(next(r for r in rows if r.get("id")=="ask"),context),generation=usage)
            except (RuntimeError, ValueError, StopIteration, KeyError) as error:
                result["error"]=str(error) or "No valid model answer."
        return result

    with ThreadPoolExecutor(len(contexts)) as pool:
        results=dict(zip(contexts,pool.map(generate,contexts)))
    print(json.dumps(results))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache",type=Path)
    commands=parser.add_subparsers(dest="command",required=True)
    g=commands.add_parser("fixtures")
    g.add_argument("directory",type=Path)
    e=commands.add_parser("ingest")
    e.add_argument("source",type=Path)
    e.add_argument("index",type=Path)
    a=commands.add_parser("ask")
    a.add_argument("index",type=Path)
    a.add_argument("question")
    a.add_argument("--model")
    a.add_argument("--citation-chain",action="store_true")
    a.add_argument("--methods",nargs="+",choices=METHODS,default=list(METHODS))
    b=commands.add_parser("benchmark")
    b.add_argument("index",type=Path)
    b.add_argument("cases",type=Path)
    b.add_argument("output",type=Path)
    b.add_argument("--models",nargs="+",default=list(FREE_MODELS))
    b.add_argument("--methods",nargs="+",choices=METHODS,default=list(METHODS))
    b.add_argument("--split",choices=("all","dev","holdout"),default="all")
    b.add_argument("--limit",type=int)
    b.add_argument("--family")
    b.add_argument("--citation-chain",action="store_true",help="Require explicit citations for every hop.")
    b.add_argument("--batch-size",type=int,default=8)
    b.add_argument("--workers",type=int,default=4)
    b.add_argument("--retry-batch-size",type=int,help="Use smaller requests when retrying missing answers.")
    b.add_argument("--retrieval-only",action="store_true")
    args=parser.parse_args()
    if args.command=="fixtures":
        from .fixtures import generate
        print(generate(args.directory))
    if args.command=="ingest":
        index=build(args.source,args.index,args.cache)
        print(json.dumps({key:index[key] for key in ("docs","errors")}))
    if args.command=="ask": ask(args)
    if args.command=="benchmark":
        if args.batch_size<1 or args.workers<1 or (args.retry_batch_size is not None and args.retry_batch_size<1): parser.error("batch size and workers must be positive")
        evaluate(args)

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError) as error:
        print(str(error),file=sys.stderr)
        sys.exit(1)

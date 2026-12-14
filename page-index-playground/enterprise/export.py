"""Export scored cases for the client workbench and a portable results file."""
import argparse
import json
from pathlib import Path

from .cli import report, write_output

def export(directory):
    latest={}
    for line in (directory/"runs.jsonl").read_text().splitlines():
        try:
            row=json.loads(line)
        except json.JSONDecodeError:
            continue
        latest[row["key"]]=row
    examples={}
    for row in latest.values():
        examples.setdefault(row["id"],[]).append(row)
    report(directory,list(latest.values()),len(examples))
    output=directory/"examples"
    output.mkdir(exist_ok=True)
    for case,rows in examples.items():
        write_output(output/(case+".json"),rows)
    return list(latest.values())

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    try:
        export(parser.parse_args().directory)
    except OSError as error:
        parser.exit(1,f"{error}\n")

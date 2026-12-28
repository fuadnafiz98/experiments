"""Create an anonymized copy of the fixture files and remap their answer keys."""
import argparse
import json
from pathlib import Path
from shutil import copyfile

def mask(source, output):
    files=output/"files"
    files.mkdir(parents=True,exist_ok=True)
    names={}
    for i, original in enumerate(sorted((source/"files").iterdir()),1):
        if not original.is_file():
            raise ValueError("The fixture corpus must be a flat directory of source files.")
        alias=f"document-{i:03d}{original.suffix}"
        copyfile(original,files/alias)
        names[original.name]=alias
    cases=json.loads((source/"cases.json").read_text())
    for case in cases:
        case["gold"]=[[names[name],locator] for name,locator in case["gold"]]
    (output/"cases.json").write_text(json.dumps(cases,indent=2)+"\n")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    mask(args.source,args.output)

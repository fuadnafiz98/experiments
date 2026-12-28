"""Pack the synthetic source corpus, index, and benchmark replays for another machine."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

def package(data, destination):
    files=[data/"cases.json",data/"index"/"current",data/"benchmark"/"summary.json"]
    snapshot=(data/"index"/"current").read_text().strip()
    if len(snapshot)!=64 or any(c not in "0123456789abcdef" for c in snapshot):
        raise ValueError("Invalid snapshot ID")
    files.extend([data/"index"/snapshot/name for name in ("index.json","vectors.npy")])
    for directory in (data/"files",data/"benchmark"/"examples"):
        files.extend(path for path in directory.rglob("*") if path.is_file())
    with ZipFile(destination,"w",ZIP_DEFLATED) as archive:
        archive.writestr("README.txt","Extract beside the page-index-playground package.json. Start the workbench with its Python dependencies and open /workbench. The packaged data is synthetic. Recorded answers require no API key. Live retrieval downloads the local embedding model on first use.\n")
        for path in files:
            archive.write(path,Path(".rag-data")/path.relative_to(data))
    with ZipFile(destination) as archive:
        if archive.testzip() is not None:
            raise OSError("Could not verify the demo archive")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data",type=Path)
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    package(args.data,args.destination)

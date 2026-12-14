"""Extract and index local documents, then retrieve comparable evidence."""
import asyncio
import csv
import hashlib
import io
import json
import re
import tempfile
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding
from openpyxl import load_workbook
from pageindex.page_index_md import md_to_tree
from PyPDF2 import PdfReader

VERSION = "rag-index-1"
EMBEDDER = "sentence-transformers/all-MiniLM-L6-v2"
FORMATS = {".pdf", ".xlsx", ".csv", ".md", ".txt"}
TOKENS = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*", re.I)
REFERENCE = re.compile(r"\b[A-Z]{1,6}-[0-9]{4,}\b")
COMMON = set("a also an and are as at by did does for from how in is it of on or the this to was what when which with would".split())

def words(text):
    return [word for word in TOKENS.findall(text.lower()) if word not in COMMON]

def table_sections(label, rows):
    iterator = iter(rows)
    header = next(iterator, None)
    if not header:
        return
    window = []
    first = 2
    for i, row in enumerate(iterator, 2):
        window.append(" | ".join("" if value is None else str(value) for value in row))
        if len(window) == 24:
            yield label, f"{label}!rows{first}-{i}" if label else f"rows{first}-{i}", "\n".join([" | ".join(str(cell or "") for cell in header), *window])
            first, window = i + 1, []
    if window:
        end = first + len(window) - 1
        yield label, f"{label}!rows{first}-{end}" if label else f"rows{first}-{end}", "\n".join([" | ".join(str(cell or "") for cell in header), *window])

def extract(path):
    match path.suffix.lower():
        case ".pdf":
            reader = PdfReader(path)
            section = []
            for i, page in enumerate(reader.pages, 1):
                text = (page.extract_text() or "").replace("\x00", "").strip()
                if text:
                    heading = text.splitlines()[0][:130]
                    section.append((heading, f"p{i}", text))
            if not section:
                raise ValueError("No PDF text layer. Run OCR before ingesting this PDF.")
            return section
        case ".xlsx":
            book = load_workbook(path, read_only=True, data_only=True)
            try:
                return [part for sheet in book for part in table_sections(sheet.title, sheet.values)]
            finally:
                book.close()
        case ".csv":
            with path.open(encoding="utf-8-sig", newline="") as stream:
                return list(table_sections("", csv.reader(stream)))
        case _:
            text = path.read_text(encoding="utf-8-sig")
            sections = re.split(r"(?m)(?=^#{1,6}\s)", text)
            offset = 1
            extracted = []
            for section in sections:
                if section.strip():
                    lines = section.strip().splitlines()
                    heading = lines[0].lstrip("# ").strip()[:130]
                    extracted.append((heading, f"line{offset}", section.strip()))
                offset += section.count("\n")
            return extracted

def embedder(cache=None):
    return TextEmbedding(EMBEDDER, cache_dir=str(cache) if cache else None, threads=2)

async def tree_sections(source, parts, directory):
    path = directory / "normalized.md"
    # Keep headings and extracted text separate to preserve stable back references.
    safe = lambda line: " ".join(line.splitlines()).lstrip("# ").strip()
    # The normalized content is indexed through PageIndex; apparent headings in
    # source bodies are escaped so each input locator maps to one leaf.
    markdown = f"# {safe(source)}\n\n"
    for title, locator, body in parts:
        body = re.sub(r"(?m)^([ \t]*)#", r"\1\\#", body)
        markdown += f"## {safe(title or source)}\n{body}\n\n"
    path.write_text(markdown,encoding="utf-8")
    with redirect_stdout(io.StringIO()):
        built = await md_to_tree(path, if_add_node_text="yes")
    roots = built["structure"]
    children = roots[0].get("nodes", [])
    if len(children) != len(parts):
        raise ValueError("PageIndex section count did not match extracted locators")
    return [dict(id=node["node_id"], title=node["title"], locator=part[1], text=node["text"])
            for part,node in zip(parts,children)]

def normalize(root):
    root=root.resolve()
    docs, errors = [], []
    with tempfile.TemporaryDirectory() as work:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in FORMATS:
                continue
            source = path.relative_to(root).as_posix()
            try:
                if not path.resolve().is_relative_to(root):
                    raise ValueError("Source points outside the selected folder")
                parts = extract(path)
                if not parts:
                    raise ValueError("No usable text or table rows")
                nodes = asyncio.run(tree_sections(source, parts, Path(work)))
                docs.append(dict(source=source, name=path.stem.replace("-", " "), nodes=nodes,
                                 sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            except Exception as error:
                errors.append(dict(source=source,error=str(error)))
    if not docs:
        raise ValueError("No supported readable documents were ingested")
    return docs,errors

def passages(docs, limit):
    rows = []
    for doc in docs:
        for node in doc["nodes"]:
            tokens = node["text"].split()
            for start in range(0,len(tokens),limit-20):
                body = " ".join(tokens[start:start+limit])
                rows.append(dict(id=f"P{len(rows)+1:05d}",source=doc["source"],name=doc["name"],
                                 locator=node["locator"],title=node["title"],text=body))
                if start+limit>=len(tokens): break
    return rows

def build(source, root, cache=None):
    docs,errors=normalize(source)
    chunks=passages(docs,90)
    nodes=passages(docs,210)
    index=dict(version=VERSION,model=EMBEDDER,docs=len(docs),errors=errors,chunks=chunks,nodes=nodes)
    root.mkdir(exist_ok=True,parents=True)
    identity=hashlib.sha256(json.dumps(index,sort_keys=True).encode()).hexdigest()
    destination=root/identity
    if not destination.exists():
        model=embedder(cache)
        texts=[f"{p['name']} {p['text']}" for p in chunks+nodes]
        vectors=np.array(list(model.embed(texts,batch_size=32)))
        with tempfile.TemporaryDirectory(dir=root) as work:
            snapshot=Path(work)/identity
            snapshot.mkdir()
            (snapshot/"index.json").write_text(json.dumps(index))
            np.save(snapshot/"vectors.npy",vectors,allow_pickle=False)
            try:
                snapshot.rename(destination)
            except OSError:
                if not destination.exists(): raise
    with tempfile.NamedTemporaryFile(dir=root, mode="w",delete=False) as handle:
        handle.write(identity)
    Path(handle.name).replace(root/"current")
    return index

class Search:
    def __init__(self,root,cache=None):
        directory=root/(root/"current").read_text().strip()
        self.index=json.loads((directory/"index.json").read_text())
        self.vectors=np.load(directory/"vectors.npy",allow_pickle=False)
        self.model=embedder(cache)
        self.chunks=self.index["chunks"]
        self.nodes=self.index["nodes"]
        self.count=len(self.chunks)
        self.cache={}
        self.counters = {"chunks": self.prepare(self.chunks), "nodes":self.prepare(self.nodes)}
        self.name_groups=defaultdict(set)
        self.content_groups=defaultdict(set)
        for record in self.nodes:
            source=record["source"]
            for token in set(words(record["name"])):
                self.name_groups[token].add(source)
            front=" ".join(record["text"].split()[:55])
            for token in set(words(record["title"]+" "+front)):
                self.content_groups[token].add(source)


    @staticmethod
    def prepare(records):
        counts=[Counter(words(f"{r['name']} {r['title']} {r['text']}")) for r in records]
        doc_frequency=Counter(word for count in counts for word in count)
        return counts, doc_frequency, np.mean([sum(count.values()) for count in counts])

    def embed(self,questions):
        missing=list(dict.fromkeys(q for q in questions if q not in self.cache))
        if missing:
            self.cache.update(zip(missing,self.model.embed(missing,batch_size=32)))

    def rank(self, query, method, k=10):
        self.embed([query])
        chunk_scores=self.vectors[:self.count] @ self.cache[query]
        if method=="dense":
            return [self.chunks[i] for i in np.argsort(-chunk_scores)[:k]]
        data, kind, semantic = (self.nodes,"nodes",self.vectors[self.count:] @ self.cache[query]) if method=="tree" else (self.chunks,"chunks",chunk_scores)
        tokens=set(words(query))
        counts,frequency,avg=self.counters[kind]
        lexical=np.zeros(len(data))
        for i,count in enumerate(counts):
            length=sum(count.values())
            lex=sum(np.log(1+(len(data)-frequency[t]+.5)/(frequency[t]+.5))*count[t]*2.2/(count[t]+1.2*(.25+.75*length/avg))
                    for t in tokens if t in count)
            lexical[i]=lex
        sem_rank=np.argsort(np.argsort(-semantic,kind="stable"),kind="stable")
        lex_rank=np.argsort(np.argsort(-lexical,kind="stable"),kind="stable")
        score=1/(20+sem_rank)+1/(20+lex_rank)
        if method in ("tree","hybrid-scoped"):
            # Use document names and section headings to route toward the most
            # specific corpus terms, then read sibling sections as needed.
            maximum=max(2,self.index["docs"]//6)
            sources=set()
            for word in tokens:
                group=self.name_groups[word]
                if 2 <= len(group) <= maximum: sources.update(group)
            if not sources:
                candidates=[self.content_groups[word] for word in tokens
                            if 2 <= len(self.content_groups[word]) <= maximum]
                if candidates:
                    rarest=min(map(len,candidates))
                    for group in candidates:
                        if len(group)==rarest: sources.update(group)
            for i,row in enumerate(data):
                if row["source"] in sources:
                    score[i]+=.036
        ids=[set(REFERENCE.findall(row["text"])) for row in data]
        collected=set()
        taken=[]
        per_source=Counter()
        for hop in range(min(k,len(data))):
            candidate=score.copy()
            for i,row in enumerate(data):
                candidate[i]+=.012*min(2,len(ids[i] & collected))
                if method in ("tree","hybrid-scoped"):
                    candidate[i]-=.014*per_source[row["source"]]
            candidate[taken]=-np.inf
            top=int(np.argmax(candidate))
            taken.append(top)
            collected.update(ids[top])
            per_source[data[top]["source"]]+=1
        return [data[i] for i in taken]

def evidence(rows,cap=4600):
    output=[]
    remaining=cap
    for row in rows:
        if remaining<=0: break
        output.append({key:row[key] for key in ("id","source","locator","title")}|{"text":row["text"][:remaining]})
        remaining-=len(output[-1]["text"])
    return output

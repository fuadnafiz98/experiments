"""Replay generated backups, prunes, restores and namespace files through reef/ and proofs/Backup.lean.

Run `python -m scripts.refine_backup --lean lean` from reef/. REEF_REFINE_SEED sets the seed.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from reef import backup, chunkstore, export, index
from reef.store import Store

SEED = 20261225
PAGE = 4096
HEADER_COUNTERS = (24, 40, 92)
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
MODEL = Path(__file__).resolve().parent.parent / "proofs" / "Backup.lean"
NAME = "subject"


class InjectedFault(OSError):
    """The failure of one file operation in the middle of a command."""


class Clock(datetime):
    """The clock of chunkstore.py, which the traces also set back."""

    current = EPOCH

    @classmethod
    def now(cls, tz=None):
        return cls.current


def text(numbers):
    return ",".join(map(str, numbers)) or "."


def join(parts):
    return "/".join(parts) or "."


def require(condition, message):
    if not condition:
        raise AssertionError(message)


@contextmanager
def failing(name, matches, allowed):
    """Let the function `name` of the os module fail at the matching call after `allowed` ones."""
    original, calls = getattr(os, name), []

    def replacement(*args, **kwargs):
        if matches(*args, **kwargs):
            if len(calls) == allowed:
                raise InjectedFault("injected")
            calls.append(args)
        return original(*args, **kwargs)

    with mock.patch.object(os, name, replacement):
        yield


class Directory:
    """One backup directory of the real code, and the commands that the model gets for it."""

    def __init__(self, folder, rng, counts):
        self.folder, self.rng, self.counts = folder, rng, counts
        self.store = Store(folder / "reef.sqlite")
        self.target = folder / "backups"
        self.symbols, self.digests, self.documents = {}, {}, {}
        self.expected, self.now, self.restores = {}, 10**7, 0
        self.pages = rng.choice((16, 16, 4, 1))
        self.commands, self.observed = [f"directory {self.pages}"], ["new"]

    def symbolic(self, data):
        """Return a file as numbers, one for each distinct page."""
        require(len(data) % PAGE == 0, f"A file of {len(data)} bytes is not made of whole pages")
        pages = (data[at : at + PAGE] for at in range(0, len(data), PAGE))
        return tuple(self.symbols.setdefault(page, len(self.symbols)) for page in pages)

    def snapshot(self):
        """Return the bytes that a backup must hold, serialized by SQLite and not by the code under test.

        SQLite's backup API starts the change counter, the schema cookie and the version-valid-for
        number of the file header again at 1.
        """
        with closing(sqlite3.connect(self.store.path)) as db:
            data = bytearray(db.serialize())
        for at in HEADER_COUNTERS:
            data[at : at + 4] = (1).to_bytes(4, "big")
        data = bytes(data)
        size = self.pages * PAGE
        for at in range(0, len(data), size):
            piece = data[at : at + size]
            self.digests[hashlib.sha256(piece).hexdigest()] = self.symbolic(piece)
        return data

    def chunks(self):
        return {path.name: path for path in (self.target / "chunks").glob("*/*")}

    def manifests(self):
        paths = sorted((self.target / "manifests").iterdir())
        plain = [path for path in paths if not path.name.startswith("named-")]
        return plain, [path for path in paths if path.name.startswith("named-")]

    def digest(self, name):
        return text(self.digests[name]) if name in self.digests else f"?{name}"

    def show(self):
        """Return the directory in the notation of the model."""

        def manifest(path):
            content = json.loads(path.read_bytes())
            stem = path.stem.removeprefix("named-")[-len("20260101T000000.000000Z") :]
            taken = datetime.strptime(stem, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=UTC)
            time = (taken - EPOCH) // timedelta(microseconds=1)
            require(content["size"] % PAGE == 0, content["size"])
            digests = ";".join(map(self.digest, content["chunks"]))
            return f"{time}:{content['size'] // PAGE}:{digests}"

        plain, named = self.manifests()
        files = sorted(
            f"{self.digest(name)}={text(self.symbolic(path.read_bytes()))}"
            for name, path in self.chunks().items()
        )
        return " ".join((join(map(manifest, plain)), join(map(manifest, named)), join(files)))

    def record(self, command, outcome):
        self.commands.append(command)
        self.observed.append(f"{outcome} | {self.show()}")
        self.counts[command.split(" ")[0]] += 1
        self.counts[f"{command.split(' ')[0]} {'refused' if outcome == 'refused' else 'done'}"] += 1

    def write(self):
        rng = self.rng
        for _ in range(rng.randint(1, 3)):
            if self.documents and rng.random() < 0.3:
                gone = rng.sample(sorted(self.documents), rng.randint(1, len(self.documents)))
                self.store.submit(NAME, {"deletes": gone})
                for key in gone:
                    del self.documents[key]
            else:
                rows = [
                    {"id": key, "a": rng.randrange(100), "text": rng.choice("xyz") * rng.randrange(4000)}
                    for key in rng.sample(range(20), rng.randint(1, 5))
                ]
                self.store.submit(NAME, {"upsert_rows": rows})
                self.documents.update((row["id"], row) for row in rows)
        if rng.random() < 0.15:
            with closing(sqlite3.connect(self.store.path)) as db:
                db.execute("VACUUM")

    def tick(self):
        self.now = max(0, self.now + self.rng.choice((-3_000_000, 0, 1, 1_000_000)))
        Clock.current = Clock(2026, 1, 1, tzinfo=UTC) + timedelta(microseconds=self.now)

    def back_up(self):
        self.tick()
        file = self.snapshot()
        path, _ = chunkstore.backup(self.store.path, self.target)
        self.expected[path] = dict(self.documents)
        self.record(f"backup {self.now} {text(self.symbolic(file))}", "ok")

    def back_up_with_fault(self):
        self.tick()
        file, writes = self.snapshot(), self.rng.randrange(6)

        def written(source, target):
            return Path(target).parent.name != "manifests"

        def manifest(source, target):
            return not written(source, target)

        try:
            with failing("replace", written, writes), failing("replace", manifest, 0):
                chunkstore.backup(self.store.path, self.target)
        except InjectedFault:
            pass
        else:
            raise AssertionError("A backup without its manifest succeeded")
        require(not list(self.target.glob("*/**/*.partial")), "A failed backup left a partial file")
        self.record(f"backup-fails {writes} {text(self.symbolic(file))}", "failed")

    def prune(self):
        keep = self.rng.choice((0, 1, 1, 2, 3))
        try:
            chunkstore.prune(self.target, keep)
            outcome = "ok"
        except ValueError:
            outcome = "refused"
        self.record(f"prune {keep}", outcome)

    def prune_with_fault(self):
        keep, before = self.rng.randint(1, 2), set(self.chunks())
        manifests = len(self.manifests()[0])
        allowed = self.rng.randrange(max(1, manifests - keep) + 3)
        try:
            with failing("unlink", lambda *args, **kwargs: True, allowed):
                chunkstore.prune(self.target, keep)
        except InjectedFault:
            dropped = manifests - len(self.manifests()[0])
            gone = join(map(self.digest, sorted(before - set(self.chunks()))))
            self.record(f"prune-fails {keep} {dropped} {gone}", "failed")
        else:
            self.record(f"prune {keep}", "ok")

    def rename(self):
        plain, named = self.manifests()
        if plain:
            position = self.rng.randrange(len(plain))
            path = plain[position]
            target = path.with_name(f"named-{len(named):04}-{path.name}")
            path.rename(target)
            self.expected[target] = self.expected.pop(path)
            self.record(f"rename {position}", "ok")

    def damage(self):
        """Change or delete one chunk file, as a disk, a copy that broke off or a person would.

        A file that an earlier cut left empty has no byte to flip and no page to cut or repeat.
        """
        rng, chunks = self.rng, self.chunks()
        if not chunks:
            return
        name = rng.choice(sorted(chunks))
        path = chunks[name]
        data = path.read_bytes()
        kinds = ("delete", "flip", "swap", "cut", "extend") if data else ("delete", "swap")
        kind = rng.choice(kinds)
        if kind == "delete":
            path.unlink()
        elif kind == "flip":
            at = rng.randrange(len(data))
            path.write_bytes(data[:at] + bytes([data[at] ^ 1 << rng.randrange(8)]) + data[at + 1 :])
        elif kind == "swap":
            path.write_bytes(chunks[rng.choice(sorted(chunks))].read_bytes())
        elif kind == "cut":
            path.write_bytes(data[: rng.randrange(len(data) // PAGE) * PAGE])
        else:
            path.write_bytes(data + data[:PAGE])
        self.counts[f"damage {kind}"] += 1
        after = "-" if kind == "delete" else text(self.symbolic(path.read_bytes()))
        self.record(f"damage {self.digest(name)} {after}", "ok")

    def restore(self):
        plain, named = self.manifests()
        for word, paths in (("restore", plain), ("restore-named", named)):
            for position, path in enumerate(paths):
                self.restores += 1
                output = self.folder / f"restored-{self.restores}" / "reef.sqlite"
                output.parent.mkdir()
                try:
                    chunkstore.restore(path, output)
                except (ValueError, FileNotFoundError):
                    require(not list(output.parent.iterdir()), "A refused restore left a file")
                    outcome = "refused"
                except (RuntimeError, sqlite3.Error) as error:
                    outcome = f"intact chunks of a damaged database: {error}"
                else:
                    outcome = text(self.symbolic(output.read_bytes()))
                    self.check_documents(output, self.expected[path])
                shutil.rmtree(output.parent)
                self.record(f"{word} {position}", outcome)

    def check_documents(self, path, expected):
        """Check that a restored file has the documents written before its backup and a sound index."""
        store = Store(path, read_only=True)
        found = {row["id"]: row for row in store.snapshot(NAME)[1]}
        require(found == expected, f"{path.name} holds other documents: {found} instead of {expected}")
        with store.transaction() as db:
            require(index.verify(store, db, NAME) == [], "A restored index is inconsistent")
        self.counts["restored databases compared"] += 1

    def plain(self):
        """Check that backup.py writes the whole file; the model of that is the identity."""
        file, output = self.snapshot(), self.folder / "plain.sqlite"
        stream = io.BytesIO()
        backup.backup(self.store.path, stream)
        backup.backup_to_file(self.store.path, output)
        require(stream.getvalue() == file == output.read_bytes(), "A plain backup differs")
        self.check_documents(output, self.documents)
        for path in self.folder.glob("plain.sqlite*"):
            path.unlink()
        self.counts["plain backups compared"] += 1

    def run(self):
        self.write()
        self.back_up()
        actions = (
            (self.back_up, 5),
            (self.back_up_with_fault, 1),
            (self.prune, 2),
            (self.prune_with_fault, 2),
            (self.rename, 1),
            (self.damage, 2 * self.rng.randrange(2)),
            (self.plain, 1),
        )
        for _ in range(self.rng.randint(3, 8)):
            if self.rng.random() < 0.7:
                self.write()
            (action,) = self.rng.choices(*zip(*actions))
            action()
        self.restore()
        return self.commands, self.observed


ATTRIBUTES = {"a": "int", "text": "string", "tags": "[]string"}
SETTINGS = (
    {"schema": {"id": "uint", **ATTRIBUTES}},
    {"schema": {"id": "string", **ATTRIBUTES}},
    {"schema": {"id": "uint", **ATTRIBUTES}, "sharding": {"num_shards": 4}},
    {
        "schema": {"id": "uint", **ATTRIBUTES, "vector": "[2]f32"},
        "distance_metric": "cosine_distance",
    },
    {
        "schema": {"id": "string", **ATTRIBUTES},
        "encryption": {"mode": "customer-managed", "key_name": "k"},
    },
)
IDS = {
    "uint": [*range(12), 100, 2**63],
    "string": [*"ab", "a b", "é", "10", "9", "\U0001f642", "\uffff"],
}
UNREADABLE = b"unreadable"
MALFORMED = (UNREADABLE, b"no JSON", b'{"a":1}', b"[" * 200, b'{"id":[1]}', b'{"id":-1,"a":[}')


def reading(lines):
    """Yield the lines of a file up to one at which reading it fails."""
    for line in lines:
        if line == UNREADABLE:
            raise OSError("The input cannot be read")
        yield line + b"\n"


class Files:
    """Namespace files of the real code in one database, in the notation of the model."""

    def __init__(self, folder, rng, counts):
        self.store, self.rng, self.counts = Store(folder / "reef.sqlite"), rng, counts
        self.values, self.settings, self.number = {}, {}, 0
        for position, settings in enumerate(SETTINGS):
            name = f"settings-{position}"
            self.store.submit(name, {"create_namespace": True, **settings})
            header = json.loads(self.dumped(name))
            require(header.pop("documents") == 0, header)
            self.settings[json.dumps(header, sort_keys=True)] = position

    def dumped(self, name):
        output = io.BytesIO()
        export.dump(self.store, name, output)
        return output.getvalue()

    def document(self, row):
        """Return a document as key:value: the rank of its ID as text, and a number for its content."""
        ids = sorted(IDS["uint"] + IDS["string"], key=lambda key: (str(key), isinstance(key, str)))
        value = json.dumps(row, sort_keys=True)
        return f"{ids.index(row['id'])}:{self.values.setdefault(value, len(self.values))}"

    def space(self, name):
        """Return a namespace, read with the store and not with the code under test."""
        with self.store.transaction() as db:
            if Store.info(db, name, optional=True) is None:
                return "absent"
            header = export._describe(db, name)
            rows = list(self.store.documents(db, name))
        header.pop("documents")
        settings = self.settings.get(json.dumps(header, sort_keys=True), "?")
        documents = sorted(map(self.document, rows), key=lambda shown: int(shown.split(":")[0]))
        return f"{settings} {','.join(documents) or '.'}"

    def create(self, position, count):
        """Create a namespace with `count` documents, some of which were written twice or deleted."""
        self.number += 1
        name, rng = f"case-{self.number}", self.rng
        settings = SETTINGS[position]
        self.store.submit(name, {"create_namespace": True, **settings})
        documents = {}
        for key in rng.sample(IDS[settings["schema"]["id"]], count):
            for _ in range(rng.choice((1, 1, 2))):
                row = {"id": key, "a": rng.choice((None, rng.randrange(-9, 9)))}
                row["text"] = "".join(rng.choices('ab \n"\\é\u2028🙂', k=rng.randrange(6)))
                row["tags"] = rng.choice(([], ["x", ""], ["t"]))
                if "vector" in settings["schema"]:
                    row["vector"] = [rng.randrange(1, 9) / 4, -0.5]
                documents[key] = row
                self.store.submit(name, {"upsert_rows": [row]})
        if documents and rng.random() < 0.2:
            gone = rng.choice(list(documents))
            del documents[gone]
            self.store.submit(name, {"deletes": [gone]})
        shown = sorted(map(self.document, documents.values()), key=lambda s: int(s.split(":")[0]))
        return name, f"{position} {','.join(shown) or '.'}"

    def edit(self, header, lines):
        """Change a file as a broken copy, a merge or a person would; return what was done."""
        rng = self.rng
        kind = rng.choice(
            (
                "none",
                "none",
                "truncate",
                "drop",
                "repeat",
                "replace",
                "malformed",
                "shuffle",
                "count",
                "header",
            )
        )
        at = rng.randrange(len(lines)) if lines else 0
        if kind == "truncate":
            del lines[at:]
        elif kind == "drop":
            del lines[at : at + 1]
        elif kind == "repeat" and lines:
            lines.insert(rng.randrange(len(lines) + 1), lines[at])
        elif kind == "replace" and lines:
            lines[at] = rng.choice(lines)
        elif kind == "malformed":
            lines.insert(at, rng.choice(MALFORMED))
        elif kind == "shuffle":
            rng.shuffle(lines)
        elif kind == "count":
            header["documents"] = rng.randrange(8)
        elif kind == "header":
            return rng.choice((b"", b"[]", b"{}", json.dumps({**header, "format": 2}).encode())), kind
        return json.dumps(header, ensure_ascii=False).encode(), kind

    def symbols(self, header, lines):
        """Return the commands of the model for a file."""
        try:
            content = json.loads(header)
            count = content.pop("documents")
            first = f"{self.settings[json.dumps(content, sort_keys=True)]}:{count}"
        except (ValueError, KeyError, TypeError, AttributeError):
            first = "-"
        shown = ("-" if line in MALFORMED else self.document(json.loads(line)) for line in lines)
        return first, ",".join(shown) or "."

    def run(self):
        """Dump a namespace, change the file or not, and load it into a namespace of some kind."""
        rng = self.rng
        position = rng.randrange(len(SETTINGS))
        source, shown = self.create(position, rng.randrange(8))
        data = self.dumped(source)
        header, *lines = data.removesuffix(b"\n").split(b"\n")
        first, rest = self.symbols(header, lines)
        commands = [f"file space {shown}", "file dump"]
        observed = [f"ok | {self.space(source)}", f"{first} {rest} | {self.space(source)}"]
        first_line, kind = self.edit(json.loads(header), lines)
        target = rng.choice(("absent", "absent", "absent", "same", "other", "occupied"))
        if target == "absent":
            self.number += 1
            name, shown = f"case-{self.number}", "absent"
        elif target == "occupied":
            name, shown = self.create(position, 2)
        else:
            other = position if target == "same" else rng.randrange(len(SETTINGS))
            name, shown = self.create(other, 0)
        commands.append(f"file space {shown}")
        observed.append(f"ok | {self.space(name)}")
        rows = rng.choice((1, 2, 3, export.LOAD_ROWS))
        with mock.patch.object(export, "LOAD_ROWS", rows):
            try:
                outcome = f"ok {export.load(self.store, name, reading((first_line, *lines)))}"
            except ValueError as error:
                partial = re.search(r"\((\d+) of -?\d+ documents loaded", str(error))
                outcome = f"failed {partial[1]}" if partial else "refused"
        first, rest = self.symbols(first_line, lines)
        commands.append(f"file load {rows} {first} {rest}")
        after = self.space(name)
        observed.append(f"{outcome} | {after}")
        if outcome.startswith("ok") and kind == "none":
            require(self.dumped(name) == data, f"The dump of a loaded namespace differs: {data}")
            self.counts["dumps of loads compared byte for byte"] += 1
        if after != "absent":
            with self.store.transaction() as db:
                require(index.verify(self.store, db, name) == [], "A loaded index is inconsistent")
        self.counts[f"file {kind} into {target}: {outcome.split(' ')[0]}"] += 1
        return commands, observed


def evaluate(lean, commands):
    """Return the answers of the model, one line for each command."""
    result = subprocess.run(
        [lean, "-DwarningAsError=true", "--run", str(MODEL)],
        input="\n".join(commands) + "\n",
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return result.stdout.splitlines()


def compare(traces, answers):
    """Return the number of traces in which the model and the code differ, and print the first few."""
    answers, differences = iter(answers), 0
    for number, (commands, observed) in enumerate(traces):
        expected = [next(answers, None) for _ in commands]
        if expected != observed:
            differences += 1
            at = next(n for n, pair in enumerate(zip(expected, observed)) if pair[0] != pair[1])
            if differences <= 3:
                print(f"Trace {number} differs at command {at}: {commands[at][:300]}", file=sys.stderr)
                print(f"  model: {expected[at]!s:.1500}", file=sys.stderr)
                print(f"  code:  {observed[at]!s:.1500}", file=sys.stderr)
    require(next(answers, None) is None, "The model printed more lines than it got commands")
    return differences


def generate(seed, directories, files, counts):
    """Run the real code; yield the commands of each trace and what the code did."""
    with tempfile.TemporaryDirectory(prefix="reef-refine-") as root:
        for number in range(directories):
            folder = Path(root) / f"directory-{number}"
            folder.mkdir()
            trace = Directory(folder, random.Random(f"{seed}/directory/{number}"), counts)
            with (
                mock.patch.object(chunkstore, "CHUNK_BYTES", trace.pages * PAGE),
                mock.patch.object(chunkstore, "datetime", Clock),
            ):
                yield trace.run()
            shutil.rmtree(folder)
        keys = Path(root) / "keys.json"
        keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
        with mock.patch.dict(os.environ, {"REEF_KEYS_FILE": str(keys)}):
            for number in range(files):
                rng = random.Random(f"{seed}/file/{number}")
                if number % 100 == 0:
                    folder = Path(root) / f"files-{number}"
                    folder.mkdir()
                    spaces = Files(folder, rng, counts)
                spaces.rng = rng
                yield spaces.run()


def main(argv=None):
    """Compare the model and the code; return 1 if they differ."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lean", default="lean")
    parser.add_argument("--directories", type=int, default=1500, help="traces of backup directories")
    parser.add_argument("--files", type=int, default=2500, help="cases of namespace files")
    parser.add_argument("--verbose", action="store_true", help="print how often each case occurred")
    args = parser.parse_args(argv)
    seed, counts = os.environ.get("REEF_REFINE_SEED", SEED), Counter()
    try:
        with mock.patch.object(os, "fsync", lambda descriptor: None):
            traces = list(generate(seed, args.directories, args.files, counts))
        commands = [command for trace, _ in traces for command in trace]
        differences = compare(traces, evaluate(args.lean, commands))
    except AssertionError as error:
        print(f"The code violates a property (seed {seed}): {error}", file=sys.stderr)
        return 1
    if args.verbose:
        for name, count in sorted(counts.items()):
            print(f"{count:6} {name}")
    print(
        f"Lean and the backup and export code agree on {len(traces) - differences} of {len(traces)} "
        f"traces with {len(commands)} commands (seed {seed})"
    )
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())

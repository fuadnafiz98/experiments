"""Generate one row per method, typed argument, type declaration, field or option."""

import ast
import csv
import json
import subprocess
from pathlib import Path

import turbopuffer

out = Path(__file__).parent
root = Path(turbopuffer.__file__).parent
assert turbopuffer.__version__ == "3.5.1"


def inspect(module):
    syntax = ast.parse(module.read_text())
    filename = module.relative_to(root).as_posix()

    def entry(node, kind, key, value):
        yield "py", filename, node.lineno, kind, key, ast.unparse(value) if value else ""
        if value:
            for literal in ast.walk(value):
                if isinstance(literal, ast.Subscript) and ast.unparse(literal.value).endswith("Literal"):
                    values = (
                        literal.slice.elts if isinstance(literal.slice, ast.Tuple) else [literal.slice]
                    )
                    for option in values:
                        yield "py", filename, option.lineno, "literal", key, ast.unparse(option)

    def walk(scope, owner=""):
        for node in scope.body:
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                yield from walk(node, owner + node.name + ".")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                not node.name.startswith("_") or node.name == "__init__"
            ):
                if not owner and module.stem not in ["vector", "_client", "pagination", "_response"]:
                    continue
                key = owner + node.name
                yield from entry(node, "method", key, node.returns)
                a = node.args
                for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                    if arg and arg.arg not in ["cls", "self"] and arg.annotation:
                        yield from entry(arg, "parameter", key + "." + arg.arg, arg.annotation)
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and not node.target.id.startswith("_")
            ):
                alias = ast.unparse(node.annotation).endswith("TypeAlias")
                yield from entry(
                    node,
                    "alias" if alias else "field",
                    owner + node.target.id,
                    node.value if alias else node.annotation,
                )
            elif (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id[:1].isupper()
                and isinstance(node.value, ast.Subscript)
            ):
                yield from entry(node, "alias", owner + node.targets[0].id, node.value)

    yield from walk(syntax)


with (out / "declarations.tsv").open("w") as f:
    writer = csv.writer(f, delimiter="\t", lineterminator="\n")
    writer.writerow(["sdk", "module", "line", "kind", "name", "type"])
    for file in sorted(root.rglob("*.py")):
        if file.parts[-2] in ["types", "resources"] or file.stem in [
            "_client",
            "_base_client",
            "_models",
            "pagination",
            "namespace",
            "vector",
            "_response",
            "_streaming",
            "_exceptions",
            "rows",
            "respond_async",
            "_types",
        ]:
            writer.writerows(inspect(file))
    raw = subprocess.check_output(["node", str(out / "declarations.cjs")], text=True)
    writer.writerows(map(json.loads, raw.splitlines()))

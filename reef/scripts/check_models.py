"""Check every formal model of Reef and compare each one with the code.

Runs every Lean file of `proofs/`, every TLC configuration of `tla/` and every comparison script,
and prints one line for each. A file that no table names is a failure, so none is forgotten.

`TLA_TOOLS_JAR` is the path of `tla2tools.jar` (1.8.0); `LEAN` and `JAVA` name other programs.
`REEF_CHECK_JOBS` (default 2) is the number of checks that run at once, and `REEF_CHECK_LOGS` a
directory that keeps the whole output of each.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).parents[1]
FORBIDDEN = re.compile(r"\b(sorry|axiom|native_decide)\b")
THEOREM = re.compile(r"^(?:@\[[^\]]*\]\s*)?(?:private |protected )?theorem ", re.MULTILINE)
SIMULATED = ("-simulate", "num=20000", "-depth", "80", "-seed", "1")
EXHAUSTIVE = ("-workers", "2", "-lncheck", "final")
VIOLATED = re.compile(r"(?:Invariant|property|Property) (\w+) (?:is|was) violated")

CONFIGURATIONS = {
    "Durability": None,
    "DurabilityEmptied": None,
    "DurabilityGroups": None,
    "DurabilityGroupsLive": None,
    "DurabilityLive": None,
    "DurabilityRivals": None,
    "DurabilityStorageErrors": None,
    "FilterWrites": None,
    "FilterWritesLive": None,
    "FilterWritesLocked": None,
    "FilterWritesNotSerialisable": "Serialisable",
    "NamespaceDrop": None,
    "NamespaceDropLive": None,
    "QueryAdmission": None,
    "QueryAdmissionLive": None,
    "QueryAdmissionMixed": None,
    "QueryAdmissionPatient": None,
    "QueryWatchdog": None,
    "QueryWatchdogLive": None,
    "VectorCache": None,
    "VectorCacheBudget": None,
    "VectorCacheFault": "CacheLeadsToEverySnapshot",
    "VectorCacheLive": None,
    "VectorCacheRebuild": None,
    "VectorCacheRollback": None,
    "WorkerBuilder": None,
    "WorkerBuilderFails": None,
    "WorkerBuilderFilters": None,
    "WorkerBuilderGivesUp": "NoBuildIsForgotten",
    "WorkerBuilderLive": None,
    "WorkerBuilderWide": None,
}
COMPARISONS = {
    "check_refinement": {},
    "refine_access": {"REEF_ACCESS_SEED": "2"},
    "refine_admission_deadline": {"REEF_ADMISSION_TRACES": "1500", "REEF_ADMISSION_REQUESTS": "200"},
    "refine_backup": {},
    "refine_bodies": {},
    "refine_durability": {"REEF_DURABILITY_REFINE_TRACES": "120", "REEF_DURABILITY_REFINE_KILLS": "3"},
    "refine_filter_writes": {"REEF_FILTER_WRITES_TRACES": "1000"},
    "refine_namespace_drop": {},
    "refine_ordered_walk": {},
    "refine_query_watchdog": {"REEF_WATCHDOG_TRACES": "1500"},
    "refine_ranking_merge": {},
    "refine_schema": {"REEF_SCHEMA_TRACES": "1000"},
    "refine_vector_cache": {"REEF_VECTOR_CACHE_TRACES": "1000"},
    "refine_worker_builder": {},
}
ARGUMENTS = {"refine_backup": ["--directories", "250", "--files", "300"]}
COUNTS = re.compile(
    r"^(?:Lean and .*|\d+ (?:histories|traces|differences).*|transcription.*|observations explained.*"
    r"|(?:traces|steps equal to TLC|steps of the server): \d+|TLC replayed .*|seed \d+: .*"
    r"|(?:documents|texts|stored|written): \d+ cases compared)",
    re.MULTILINE,
)


def execute(command, **settings):
    """Return the exit code and the whole output of a program that reads nothing."""
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=os.environ | settings,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return done.returncode, done.stdout


def check_proofs(path):
    """Whether Lean accepts all theorems of a file that leaves nothing unproven."""
    text = path.read_text()
    if found := FORBIDDEN.search(text):
        return False, f"uses {found[0]}", text
    code, output = execute([os.environ.get("LEAN", "lean"), "-DwarningAsError=true", str(path)])
    return code == 0, f"{len(THEOREM.findall(text))} theorems", output


def check_configuration(path, violated):
    """Whether TLC finds no error, or exactly the violation that a configuration exists to show."""
    module = max(
        (spec.stem for spec in path.parent.glob("*.tla") if path.stem.startswith(spec.stem)), key=len
    )
    with tempfile.TemporaryDirectory() as states:
        code, output = execute(
            [
                os.environ.get("JAVA", "java"),
                "-XX:+UseParallelGC",
                "-cp",
                os.environ["TLA_TOOLS_JAR"],
                "tlc2.TLC",
                "-noGenerateSpecTE",
                "-metadir",
                states,
                *(SIMULATED if path.stem == "VectorCacheFault" else EXHAUSTIVE),
                "-config",
                str(path),
                str(path.with_name(f"{module}.tla")),
            ]
        )
    found = set(VIOLATED.findall(output))
    if violated:
        if found != {violated}:
            return False, f"has to violate {violated} but violates {sorted(found)}", output
        return True, f"violates {violated}, as it must", output
    states = re.findall(r"([\d,]+) distinct states found", output)
    complete = "Model checking completed. No error has been found." in output
    return (
        code == 0 and complete and not found,
        f"{states[-1] if states else 'no'} distinct states",
        output,
    )


def check_comparison(name, arguments, settings):
    """Whether a script finds no difference between a model and the code."""
    code, output = execute([sys.executable, "-m", f"scripts.{name}", *arguments], **settings)
    counts = [line.strip().rstrip(":") for line in COUNTS.findall(output)]
    return code == 0 and bool(counts), "; ".join(counts) or "no counts", output


def plan(export):
    """Return the name of every check with its function and arguments, the longest kinds first."""
    specified = {path.stem for path in (ROOT / "tla").glob("*.cfg")}
    scripts = {path.stem for path in (ROOT / "scripts").glob("refine_*.py")} | {"check_refinement"}
    if wrong := (specified ^ CONFIGURATIONS.keys()) | (scripts ^ COMPARISONS.keys()):
        raise SystemExit(f"Only the tables or only the directories have {sorted(wrong)}")
    checks = {}
    for path in sorted((ROOT / "tla").glob("*.cfg")):
        checks[f"tla/{path.name}"] = (check_configuration, path, CONFIGURATIONS[path.stem])
    for name in sorted(scripts):
        arguments = export if name == "check_refinement" else ARGUMENTS.get(name, [])
        checks[f"scripts/{name}.py"] = (check_comparison, name, arguments, COMPARISONS[name])
    for path in sorted((ROOT / "proofs").glob("*.lean")):
        checks[f"proofs/{path.name}"] = (check_proofs, path)
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("names", nargs="*", help="run only the checks that match, as in 'tla/Vector*'")
    parser.add_argument("--export", type=Path, help="passed on to check_refinement")
    options = parser.parse_args(argv)
    names, jar = options.names, Path(os.environ.get("TLA_TOOLS_JAR", ""))
    if not jar.is_file():
        parser.exit(2, "Set TLA_TOOLS_JAR to the path of tla2tools.jar 1.8.0.\n")
    os.environ["TLA_TOOLS_JAR"] = os.environ["TLA2TOOLS"] = str(jar.resolve())
    checks = plan(["--export", str(options.export.resolve())] if options.export else [])
    if names:
        checks = {n: c for n, c in checks.items() if any(fnmatch(n, name) for name in names)}
    logs = os.environ.get("REEF_CHECK_LOGS")
    if logs:
        Path(logs).mkdir(parents=True, exist_ok=True)
    failed = []
    began = time.monotonic()

    def timed(name):
        start = time.monotonic()
        function, *arguments = checks[name]
        return *function(*arguments), time.monotonic() - start

    with ThreadPoolExecutor(int(os.environ.get("REEF_CHECK_JOBS", "2"))) as pool:
        running = {pool.submit(timed, name): name for name in checks}
        for future in as_completed(running):
            name = running[future]
            passed, summary, output, seconds = future.result()
            print(f"{'ok  ' if passed else 'FAIL'} {name}: {summary} ({seconds:.0f} s)", flush=True)
            if logs:
                (Path(logs) / f"{Path(name).name}.log").write_text(output)
            if not passed:
                failed.append(name)
                print(
                    f"{output[:2000]}\n...\n{output[-2000:]}" if len(output) > 4000 else output,
                    file=sys.stderr,
                )
    print(f"{len(checks) - len(failed)} of {len(checks)} passed in {time.monotonic() - began:.0f} s")
    return int(bool(failed) or not checks)


if __name__ == "__main__":
    sys.exit(main())

---
name: verify-reef-models
description: Run and maintain the Lean and TLA+ models of Reef and of Shoal's permission scope. Use when a change touches a file named in the coverage table of reef/VERIFICATION.md, when a model check fails, or when asked whether something is formally verified.
---

# Verify the Reef and Shoal models

## What a pass means

A pass means each model satisfies its theorems or invariants within its stated bounds, and the real code agreed with the model on the generated cases of that run. It does not prove the Python or TypeScript source. `reef/VERIFICATION.md`, section "What formally verified means here", states the limits, and its coverage table has one row for every module in `reef/reef/`, including the modules with no model.

## Run

From `reef/`, with Lean 4.8.0 on `PATH` and `TLA_TOOLS_JAR` set to the pinned `tla2tools.jar` (version and checksum are in `.github/workflows/reef.yml`):

```bash
python -m scripts.check_models
```

It takes about 15 minutes on four cores. One model alone: `python -m scripts.refine_<name>` for a Lean model, and the TLC line in that model's README for a TLA+ model. Shoal: `npm run verify:scope` in `shoal/`.

## Where each check is described

Each model has a README beside it: `reef/proofs/README-<name>.md`, `reef/tla/README-<name>.md` and `shoal/proofs/README.md`. Each one gives the property in one sentence, the harm if it breaks, the files and functions it covers, the bounds and assumptions, what is left out, and the faults that were planted to show the check can fail.

## When a check fails

1. Read the failing trace as steps in the code's own names; the README maps model names to functions.
2. Replay those steps against the real code. If the code misbehaves, it is a bug: report it with the steps and leave the property and the model as they are.
3. If the code is right and the model no longer matches it, update the model in a change of its own, plant one fault again to show the check still fails, and move the sync commit.
4. Configurations named `*Lost`, `*GivesUp`, `*NotSerialisable`, `*Overlap` and `*Fault` are expected to end in a violation. They document known findings, listed under "Findings of the models" in `reef/VERIFICATION.md`.

## Keeping it in step

The sync commit of a model is the last commit that touched its README: `git log -1 --format=%h -- <README>`. A change to a covered file after that commit is unchecked until someone confirms the model still matches it and touches the README to say so. Outcomes to report per check: in sync, updated, bug, or blocked.

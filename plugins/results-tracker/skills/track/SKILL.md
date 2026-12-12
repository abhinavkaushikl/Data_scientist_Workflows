---
name: track
description: Record every stage result now (briefs, formulations, explainer reports, connection maps, EDA) in the results repository, results/, keeping every version, then report what is current for each problem and what changed.
argument-hint: "[problem name]"
disable-model-invocation: true
allowed-tools: Read, Bash(python3 *)
---

# Record results now

1. From the project folder, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/track.py"`. It records every new or changed result in `results/` and prints what it recorded.
2. Read `results/README.md`. If a problem name is given below, also read `results/<problem>/README.md`.
3. Report briefly:
   - what was recorded just now, from the script's output;
   - for each problem, the current version of each stage, and which stages are not recorded yet;
   - for a named problem, anything its page shows as not in the working folder any more, or built from an inferred input.

   Quote only what those files say. Don't edit, move or delete anything in `results/`: the tracker owns it, and recorded copies are permanent.

Problem name (optional):

$ARGUMENTS

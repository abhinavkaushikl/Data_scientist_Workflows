# Results Tracker

The pipeline's results repository. Each stage saves its result in its own folder (`briefs/`, `formulations/`, `explanations/`, `connections/`, `eda/`), and a re-run can replace an earlier file. The results tracker keeps every version in one place, `results/`. For each version it records what changed and what it was built from, so the modelling stage, or a person, can see what is current and trace any model back to the exact inputs behind it.

It has no agent and uses no tokens. It is one Python script (standard library only), run by a hook or by hand.

## What it does

When a Claude Code turn or a subagent finishes, the plugin's `Stop` and `SubagentStop` hooks run `scripts/track.py`. It scans the stage folders of the project folder for dated results, `<folder>/<YYYY-MM-DD>-<name>.<ext>`, and groups them by problem: `<name>` without its date and without the `-2`, `-3` suffix agents add when a file already exists. For each file whose content is new, it:

1. copies the file, read-only, to `results/<problem>/versions/<result>/v<N>/`;
2. adds the version to `results/<problem>/manifest.json`, with its hash, when it was written and recorded, which session recorded it, what changed since the last version (changed JSON keys, or lines added and removed), and what it was built from;
3. regenerates `results/<problem>/README.md`, `results/<problem>/CHANGELOG.md` and `results/README.md`.

| Result | Stage folder | Built from |
|---|---|---|
| Brief | `briefs/*.json` | |
| Formulation | `formulations/*.json` | the brief named in `agent_metadata.input_file` |
| Formulation debate | `formulations/*.debate.md` | the brief (inferred) |
| Explainer report | `explanations/*.html` | the formulation (inferred) |
| Connection map | `connections/*.json` | the formulation named in `agent_metadata.input_file` |
| EDA findings, EDA report | `eda/*.json`, `eda/*.html` | the formulation and the connection map (inferred) |

"Inferred" means the file doesn't name its input, so the tracker takes the newest version of that input written before the file. Each lineage entry says which way it was found.

The tracker never deletes a recorded copy. If a result is removed from its stage folder, its versions stay, and the history and the problem page say it is no longer in the working folder. Restoring old content makes a new version that names the version it matches. Files in subfolders, such as `eda/<run>/` and `connections/audit/`, are not recorded.

## The results repository

```
results/
  README.md                       every problem and the current version of each stage
  <problem>/
    README.md                     the current results, then a summary for modelling
    CHANGELOG.md                  every recorded update, newest first
    manifest.json                 every version of every result, with lineage (for agents)
    versions/<result>/v<N>/<file> recorded copies: read-only, never changed
```

The problem page's summary for modelling is copied word for word from the current versions: the problem statement and success measures (brief), the ML problems with their targets and the business metrics (formulation), the data sources (connection map), and from the EDA findings the data-quality issues, recommended treatments (not applied), key findings, leakage risks, limitations, recommendations and the hand-off to the next stage. Nothing in it is added or interpreted.

A modelling agent should read `results/<problem>/manifest.json`. Its `current` block gives, for each result, the version, the recorded copy, the hash and whether the working file still matches it. Use the recorded copies, which never change. The lineage of a model is then the list of versions it read.

## Install and use

```bash
claude plugin install results-tracker@datascientist-agents
```

Once it is installed, there's nothing to do: every agent's result is recorded when its turn ends. To record by hand, or to see what is current:

```bash
/results-tracker:track [problem]                 # inside Claude Code
python3 plugins/results-tracker/scripts/track.py # from a shell, in the project folder
```

Options: `--root DIR` (project folder; default `$CLAUDE_PROJECT_DIR`, else the current folder), `--rebuild` (regenerate every page) and `--quiet`.

## Safety

- It reads only the stage folders and writes only under `results/`. It does nothing in a folder without dated stage results, so it stays silent in your other projects.
- In hook mode it prints nothing, always exits 0 and never blocks a turn. Errors go to `results/.tracker.log`.
- A damaged `manifest.json` is never overwritten: the hook logs the error, and a manual run fails with a message, so no history is lost.
- A lock keeps two hooks (a turn's and a subagent's) from writing at once.
- `RESULTS_TRACKER=off` switches it off. Every agent test in this marketplace sets it, because those tests check that nothing appears outside the agent's own output folder.
- Recorded copies hold whatever the results hold. In the grocery example they include the EDA findings, which reveal the dummy data's answer key, so never give `results/` to an agent under test.

## Tests

```bash
python3 plugins/results-tracker/test/track-test.py
```

82 checks in about 2 seconds, on throwaway project folders. They cover a first run with lineage, a second run that changes nothing, touched but unchanged files, changed JSON and HTML, a newer dated file and a `-2` file, restored content, removed files, two problems, invalid JSON, hook mode (silent, uses `CLAUDE_PROJECT_DIR` over the shell's folder, names the session), bad hook input, a damaged manifest, `RESULTS_TRACKER=off`, and the real grocery samples. A headless Claude Code run with the plugin loaded confirmed that the `Stop` hook records a brief, and that `RESULTS_TRACKER=off` stops it.

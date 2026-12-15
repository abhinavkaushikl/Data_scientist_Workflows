# Results

The results repository: every result each stage has saved, for every problem, with every version kept. The results tracker records them each time an agent finishes, or when you run `/results-tracker:track`. Generated; don't edit it by hand.

| Problem | Brief | Formulation | Explainer report | Connection map | EDA findings | Last update |
|---|---|---|---|---|---|---|
| [grocery-delivery-delays](grocery-delivery-delays/README.md) | v1 approved | v1 | v1 | not yet | v1 | 2026-12-11 20:14 |

## Using it for modelling

Open a problem's `manifest.json`. Its `current` block names the current version of every result and its recorded copy under `versions/`. Recorded copies never change, so a model can always be traced back to the exact brief, formulation, connection map and EDA it was built from. Each version's `built_from` gives that lineage, and its `change` says what differs from the version before.

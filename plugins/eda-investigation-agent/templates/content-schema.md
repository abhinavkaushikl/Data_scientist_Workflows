# Report content schema

You write `eda/<name>/report-content.json`. `scripts/build_report.py` checks it, fills every chart
from `eda/<name>/results/`, resolves `{=...}` references, and writes the HTML from
`report-template.html`. Never edit the template or write HTML yourself.

## Top level

```json
{
  "meta": {
    "title": "Grocery delivery delays · EDA",            // required: browser tab and sidebar
    "kicker": "Stage 5 · EDA investigation",              // small line above the headline
    "source": "formulations/<file> + connections/<file>", // shown under the sidebar title
    "chips": ["Read-only investigation", "No models trained"],
    "footer": ["One paragraph per string."]
  },
  "hero": {
    "headline": "What the delivery data actually says",
    "lede": "One sentence. May use {=refs}.",
    "kpis": [{"value": "{=t_desc.n|int}", "label": "Orders analysed", "note": "optional", "tone": "warn"}],
    "intro": [{"who": "A", "text": "..."}, {"who": "B", "text": "..."}, {"who": "C", "text": "..."}]
  },
  "glossary": [{"term": "P90", "definition": "The value 90% of orders are below."}],
  "sections": [ ... exactly 16, in the order below ... ]
}
```

`hero.intro` is optional: without it the three scientists introduce themselves with default lines.
A glossary term written as `{{P90}}` in any text shows its definition on hover.

## Sections: exactly these ids, in this order

| # | id | Title the template shows |
|---|---|---|
| 1 | `summary` | Executive summary |
| 2 | `context` | Business problem and ML context |
| 3 | `inventory` | Dataset inventory |
| 4 | `quality` | Data quality assessment |
| 5 | `missing` | Missing-value investigation |
| 6 | `treatment` | Data treatment discussion |
| 7 | `univariate` | Univariate EDA |
| 8 | `bivariate` | Bivariate and multivariate EDA |
| 9 | `target` | Target variable analysis |
| 10 | `ml-eda` | ML-specific EDA |
| 11 | `features` | Feature investigation |
| 12 | `leakage` | Data leakage investigation |
| 13 | `segments` | Segment and cohort analysis |
| 14 | `findings` | Key findings and recommendations |
| 15 | `discussion` | Final discussion between the scientists |
| 16 | `handoff` | Handoff to the next ML agent |

```json
{"id": "quality", "title": "Data quality assessment", "nav": "Quality",
 "takeaway": "One sentence: the section's conclusion.", "blocks": [ ... at least one ... ]}
```

`title` defaults to the table above; `nav` is the short sidebar label.

## Blocks

Every block may have `heading` (an h3 above it) and `intro` (a sentence under the heading).

| type | fields |
|---|---|
| `text` | `text`: a string or a list of paragraphs |
| `list` | `items`: strings; `style`: `bullets` (default), `numbers` or `checks` |
| `kpis` | `items`: `[{value, label, note?, tone?}]`, tone `ok`, `warn` or `bad` |
| `chart` | see Charts |
| `table` | `columns`: `[{label, num?}]` and `rows`: lists of cells; **or** `data_ref` (a list of records in results) with `fields`: `[{key, label, num?, format?}]` (`key` may be dotted, e.g. `flag.rate`); `caption` |
| `finding` | `id` (F1...), `title`, `text`, `severity` `high`/`medium`/`low`/`info`, `confidence` `high`/`medium`/`low`, `evidence`: strings |
| `findings` | `items`: a list of `finding` objects, shown two per row |
| `cards` | `items`: `[{id?, tag?, title, text?, items?}]` |
| `callout` | `title`, `text`, `items`; `tone` `ok`, `warn`, `bad` or none |
| `scene` | a discussion: `turns` `[{who: "A"|"B"|"C", text}]`, `decision` (required), `caption` |
| `details` | a collapsed technical discussion: `summary`, `blocks` (any blocks except `details`) |

A scene must include all three scientists and end with a `decision`: the build fails otherwise.
Keep each turn to one to three sentences. A = Senior Data Scientist (data exploration),
B = Principal Data Scientist (scientific validation), C = Business-to-ML Expert (business relevance).

In any text: `**bold**`, `` `code` ``, `{{glossary term}}`, and status chips `[[ok:Safe]]`,
`[[warn:Review]]`, `[[bad:Leakage]]`, `[[info:Note]]`, `[[un:Unknown]]`. Chips carry a label, so
status is never shown by colour alone.

## Charts

```json
{
  "type": "chart", "kind": "line",
  "data_ref": "t_daily",                       // a result key, or a path inside one: "t_by_zone.groups"
  "title": "Daily mean delivery time",         // required
  "subtitle": "optional",
  "x": {"label": "Date"},                      // label required for line, bar, hist, scatter
  "y": {"label": "Mean delivery time", "unit": "min", "format": "num0"},  // label required except stem, heatmap
  "interpretation": "What the chart shows, with {=refs} for numbers.",    // required
  "why_it_matters": "Why it matters for the formulation.",                // required
  "source": "orders, order_events",            // tables the result came from
  "height": 300
}
```

Axis options: `label`, `unit` (shown in brackets and in tooltips), `format` (see Formats),
and for line charts `min`, `max`, `zero: false` (do not force the axis to start at 0).

Kinds and the result each needs (the edalib function that makes it):

| kind | data_ref points to | extra fields |
|---|---|---|
| `line` | `{x, values}` (`resample`) or `{x, series:[{name, values, lo?, hi?}]}` (`series`). `data_ref` may be a list of refs, merged on x: `[{"ref": "a", "name": "P50"}, {"ref": "b", "name": "P90", "dash": true}]` | `markers`: `[{x, label}]` dated events; `hlines`: `[{y, label}]`; `styles`: `{"series name": {slot, thin, dash}}`; `series_name` |
| `bar` / `hbar` | `{categories, series}`; or `freq()` output (`value: "pct"` for shares); or a list of records (`group_summary`) with `category_key` and `value_keys`: `[{key, name, lo?, hi?, n?, slot?}]`, e.g. `{"key": "flag.rate", "lo": "flag.lo", "hi": "flag.hi", "n": "flag.n", "name": "share ≥45 min"}`; or a `{name: number}` map | `hlines`, `styles`, `series_name` |
| `hist` | `histogram()` output | `markers`: `[{x, label}]` thresholds; values outside the range are reported, not hidden |
| `box` | `{groups: [box(), ...]}` | `hlines` |
| `stem` | `acf()` / `pacf()` output | `lag0: true` to draw lag 0 |
| `heatmap` | `{rows, cols, values}` (`corr_matrix`, `missing_by_period`, `category_over_time`) | `format`, `unit`, `scale: "diverging"`, `domain: [lo, hi]` |
| `scatter` | `{points: [[x, y], ...]}`, `{x: [...], y: [...]}` or `{series: [{name, points}]}` | `hlines` |

Charts with two or more series get a legend automatically; line charts with up to four series also
get end labels. Every chart gets a hover tooltip and a "Show data" table. Use `slot` (0-7) to keep a
series the same colour across charts. Do not plot more than six series in one chart.

## References and formats

Write numbers as references, `{=key.path|format}`, wherever text quotes a computed value:

- `{=t_desc.median|num1}`: field of a result;
- `{=t_by_zone.groups[2].median|num1}`: list index;
- `{=zone_rates[group=east].flag.rate|pct1}`: the item of a list whose `group` is `east`.

| format | use for | example |
|---|---|---|
| `int` | counts | 1234.56 → `1,235` |
| `num0` ... `num3` | measurements, with 0-3 decimals | 1234.56 → `1,234.6` (`num1`) |
| `pct0` ... `pct2` | a share stored as 0-1 | 0.1234 → `12.3%` (`pct1`) |
| `pctv0`, `pctv1` | a value already in percent | 37.25 → `37.2%` (`pctv1`) |
| `pp1` | a difference of two shares, in points, signed (don't type your own `+`) | 0.1234 → `+12.3 pp` |
| `pval` | a p-value | 0.00002 → `< 0.001`, 0.2345 → `0.234` |
| `date` | the date part of an ISO time | `2026-10-09T14:05` → `2026-10-09` |
| `raw` | the value as stored | |

With no format, whole numbers get thousands separators and decimals get a sensible precision.

The build audits every number written as a literal: it must match a computed result, a number in the
formulation or connection map, or be a date, a year, an id such as ML1, or a small count (12 or less).
Fix every "unverified number" warning: use a reference, or compute and save the number first.

## Build

```bash
python3 <plugin>/scripts/build_report.py eda/<name>/report-content.json \
  --findings eda/<name>/findings.json \
  --out-html eda/<YYYY-MM-DD>-<name>.html --out-json eda/<YYYY-MM-DD>-<name>.json \
  --inputs formulations/<file>.json connections/<file>.json --strict
```

The findings JSON may use the same `{=...}` references; they are resolved in the output JSON.
On errors nothing is written and every problem is listed. `eda/<name>/build-log.json` records the
counts, the results used and any unverified numbers.

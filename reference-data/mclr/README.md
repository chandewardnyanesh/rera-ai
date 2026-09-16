# SBI MCLR history

`sbi_highest_mclr.csv` in this directory is the source for the `mclr_rates`
table. Delay interest under RERA s.18 is computed from it, so every row must be
traceable to an SBI publication.

## Format

    effective_from,annual_rate,source
    2020-01-10,0.0815,"SBI press release dated ..., <URL>"

- `effective_from`: ISO date the rate took effect (confirm with counsel whether
  the announcement date or the effective date is what the Authority uses).
- `annual_rate`: the highest MCLR as a **fraction** (8.15% is `0.0815`).
  Values outside 0.01–0.30 are rejected.
- `source`: where the figure came from. Required.

## Loading

    python -m packages.core.relief.cli import-mclr reference-data/mclr/sbi_highest_mclr.csv --dry-run
    python -m packages.core.relief.cli import-mclr reference-data/mclr/sbi_highest_mclr.csv

Re-importing the same file changes nothing. A row whose rate differs from what
is stored is refused unless `--allow-correction` is given.

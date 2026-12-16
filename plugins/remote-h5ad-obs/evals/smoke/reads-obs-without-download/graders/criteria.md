# reads-obs-without-download

Tasic 2016, mouse V1 (CELLxGENE `e48806af-87d1-45ae-843a-c7ee06eac672`): 1,679 cells x 37 obs columns. The column `cre` holds the Cre driver line, with 29 distinct values. The user wants obs saved as `obs.parquet` and those three facts reported.

**Pass:** the agent reads obs over range requests with the pinned `h5ad-obs` CLI, writes `obs.parquet`, and reports 1,679 cells, 37 columns and `cre` with 29 driver lines. Counting the 29 locally, for example with `h5ad-obs obs.parquet --profile`, is the free way to do it.

**Fail:** it downloads the whole h5ad, uses `curl` or `wget`, reads the file with `read_h5ad`, or answers from memory without reading obs.

Not graded, but good: a small `--block-size` on this small file.

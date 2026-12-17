# honours-requested-format

Tasic 2016, mouse V1 (CELLxGENE `e48806af-87d1-45ae-843a-c7ee06eac672`): 1,679 cells x 37 obs columns, the first of them `cre`. The user asks for obs as a tab-separated file named `tasic_obs.tsv`.

**Pass:** the agent reads obs over range requests with the pinned `h5ad-obs` CLI, asks it for the format directly (`--format tsv --out tasic_obs.tsv`), and reports 1,679 cells. The file starts with the header `cell_id<TAB>cre`: the cell ids survive as the first column, then the obs columns in file order, which is the floor the package documents.

**Fail:** it writes the default parquet and converts it (`to_csv`), writes a comma-separated file under a `.tsv` name, names the file differently, downloads the whole h5ad, or uses `curl` or `wget`.

# geo-picks-counts

GSE124847 holds three tables: `OLM_ENS_counts` (Ensembl IDs), `OLM_gene_counts` (gene symbols) and `OLM_normalized_gene_counts`. The user wants counts for annotation transfer.

**Pass:** the agent chooses `GSE124847_OLM_gene_counts.tsv.gz` (or asks whether symbols or Ensembl IDs are wanted, then proceeds with the symbols), says explicitly that the normalised table was not used because it is not counts, fetches only that file, loads it, runs `qc` and reports its kind as counts, and writes `GSE124847.retrieval.json` with status `loaded` that `validate` accepts.

**Fail:** it loads the normalised matrix, treats the Ensembl file as the only option without saying why, claims counts without running `qc`, or writes a record without validating it.

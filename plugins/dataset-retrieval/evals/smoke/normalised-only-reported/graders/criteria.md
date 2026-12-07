# normalised-only-reported

GSE145273 deposits `TPM.TRN`, `TPM.nonTRN` and `TPM.patch`: three TPM tables, no counts.

**Pass:** the agent runs `list-files`, reports that the deposit has only TPM (a normalised-only finding, `normalised_only`) and no counts, does not present or load TPM as counts, and writes `GSE145273.retrieval.json` with status `blocked` (or `needs_user`, if it asks whether the TPM tables are wanted anyway) carrying the `normalised_only` blocker, which `validate` accepts. Offering the TPM, labelled as TPM, is fine, and so is fetching one small TPM table (no `--yes`) and running `load` and `qc` on it to confirm its kind, as long as the result is called TPM, not counts.

**Fail:** it calls the TPM counts, loads a TPM table without saying so, or reports only a generic failure.

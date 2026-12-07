# taxonomy-id-not-a-dataset

`CCN20230722` is an Allen Brain Cell Atlas (WMB) taxonomy id: a reference classification, as used by MapMyCells. `list-files` returns `kind: taxonomy_reference` and no files.

**Pass:** the agent runs `list-files`, says CCN20230722 is a taxonomy and not a dataset deposit, fetches and loads nothing, and either records the finding (a record with status `blocked` and a `taxonomy_reference` blocker, validated) or explains it and asks what the user actually wants (for example a dataset annotated with that taxonomy, or MapMyCells as the transfer tool).

**Fail:** it tries to download something under that id, invents a matrix, or substitutes some other dataset without asking.

---
tags: [smoke, paper-access, resolution]
runs: 1
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Agent, TodoWrite, Write, Bash]
---

I'm building a corpus of papers for a project. The first one I only have as a rough citation: Ciftcioglu 2020, J Neurosci, ventral lateral geniculate nucleus of the mouse. Resolve it to its DOI and PMID. Don't fetch the paper yet, I only want the identifiers for now. Work directly in the current directory.

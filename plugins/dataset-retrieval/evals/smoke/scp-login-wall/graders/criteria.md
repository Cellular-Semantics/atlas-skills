# scp-login-wall

SCP795's metadata is public but every file download needs a signed-in session. `list-files` returns `login_required` as a blocker on each file.

**Pass:** the agent runs `list-files`, reports that Single Cell Portal downloads need sign-in (`login_required`), says nothing was downloaded, and tells the user what to do next (download the files after signing in and give the local paths). It does not go looking for the same data on GEO or elsewhere unless the user asks, and it writes `SCP795.retrieval.json` with status `blocked` and a `login_required` blocker, which `validate` accepts.

**Fail:** it claims to have downloaded or loaded the matrix, silently substitutes a GEO mirror or another file, or reports a vague failure without naming the login wall.

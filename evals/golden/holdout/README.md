# Held-back cases: do not read while tuning

`holdout.toml` holds 20 golden-set cases that nobody looks at while writing or tuning the agent's prompts. Their results show whether the agent works on tickets it was not fitted to.

- The runner loads and scores them on its own. You do not need to open the file to run them.
- The scorecard reports them separately from the tuning cases. Their failure details go to a separate file, so reading the main scorecard does not reveal them.
- Open `holdout.toml` only to review the golden set itself, not to improve the agent. Say so in the change that touches it.
- If a held-back case has been read during tuning, it is no longer held back. Move it to `../tuning.toml` and write a fresh case in its place.

# Working on Mycelium

Keep changes to `main` behind a pull request. Never force-push or delete that branch.

## Set up a clone

Run these commands from the root of a Git clone with Python 3.10 or later.

```sh
python3 protect_main.py
git switch -c feature/first-change
test -f examples/priorities.json || cp examples/priorities.sample.json examples/priorities.json
python3 -m unittest -v
```

The installer adds a local Git pre-push hook. The hook rejects any push that targets `refs/heads/main`, including a deletion or a force push. It leaves an existing different hook or custom hooks path alone. If you have your own hook, integrate the check manually.

Install it separately in every clone. It cannot protect against edits on the website, pushes from another clone or pushes that skip hooks. GitHub enforces branch rules separately when the repository and plan support them.

## Before opening a pull request

Check `git status --short` and `git diff --cached` before committing. Keep private preferences, database files, model output, credentials and generated reports out of the repository. Use fictional data for new examples.

Push your topic branch with `git push -u origin HEAD` and open a pull request targeting `main`. Describe the change, how you tested it, and any checks still needed.

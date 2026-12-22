# quality-gate

A CI check shared by Matt's repositories. It fails a change that:

- adds a copy of code that already exists, or edits one copy of a pair without the other
- makes a function or file that's already too big even bigger, or adds a new one that's too big

It exists because copies drift. A fix lands in one copy and not the other, and the two places quietly start behaving differently. EchoFin's review in December 2026 found ten real bugs that came from exactly that. Copies that were already in a repository don't fail the check. They fail it once someone edits one of them, which is when they should be merged.

Oversized code gets the same treatment: a function or file that's already over a limit doesn't fail the check until a change makes it bigger. That's the moment the new code should go into its own function or type instead.

Under the hood, the copy check is [jscpd](https://github.com/kucherenko/jscpd) 5 comparing the change with the commit it builds on (`--baseline-from-ref`, `--fail-on-new-clones`). Near-copies are matched by syntax tree (`--similarity`), so renamed variables and one-sided edits still count. The size check is `sizes.py` using [lizard](https://github.com/terryyin/lizard), which counts lines of code without comments or blank lines, so well-commented code isn't penalised.

## Use it in a repository

Copy `templates/copy-check.yml` to `.github/workflows/copy-check.yml`. It runs on pushes to `main` or `master` and on pull requests.

`fetch-depth: 0` is required, because the check needs the earlier commit to compare with.

This repository has to stay public. GitHub doesn't let a public repository use an action from a private one, whatever the action's access setting says, so making it private breaks the check in every public repository that calls it.

## Run it before committing

On the homelab, run this from anywhere inside a repository:

```
~/bin/quality-check
```

It compares your working tree, uncommitted changes included, with the remote's default branch. It runs the same `check.sh` as CI, under a 1 GB memory cap.

## When it fails

Each `Clone found ... [NEW]` names two places. Either one of them is new, or one of them changed and the other didn't. Pull the shared part into one function, type or component that both places use, passing in whatever differs. If you were fixing a bug in one copy, make sure the fix reaches every place that uses it.

Don't raise a setting, add an ignore, or skip the check to get a change through.

## Size limits

These are set at the top of `sizes.py`. All of them count lines of code, not comments.

- A function: 60 lines. A SwiftUI `body`: 80 lines.
- A file: 400 lines. A file that's already over can still grow by 10 lines in one change, so a small bug fix doesn't have to wait for a split.
- Decision points in one function: 15.
- Parameters: 6.

A function moved to another file unchanged, during a split, is recognised by its name and isn't counted as new.

The limits apply to every repository alike, and there's no per-repository override. A limit that needs raising for one project is a sign the code needs splitting.

## Copy check settings

The defaults live at the top of `check.sh`:

- About 70 tokens minimum, roughly 8 to 10 lines.
- 0.85 similarity for near-copies.
- Programming languages only.
- Vendored and build folders are ignored. Everything in `.gitignore` is skipped too.

A repository can set any of these in its own `.jscpd.json`. A key set there wins over the default. Only do that for code that really isn't yours to merge, like generated sources or vendored copies:

```json
{
  "ignore": ["**/Generated/**", "**/node_modules/**"]
}
```

Setting `ignore` replaces the default ignore list, so include the default entries you still want.

## Versions

`v1` is a moving tag on the latest compatible release. jscpd itself is pinned in `check.sh`, as `JSCPD_VERSION`.

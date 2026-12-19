# quality-gate

A CI check shared by Matt's repositories. It fails when a change adds a copy of code that already exists, or edits one copy of a pair without the other.

It exists because copies drift. A fix lands in one copy and not the other, and the two places quietly start behaving differently. EchoFin's review in December 2026 found ten real bugs that came from exactly that. Copies that were already in a repository don't fail the check. They fail it once someone edits one of them, which is when they should be merged.

Under the hood it's [jscpd](https://github.com/kucherenko/jscpd) 5 comparing the change with the commit it builds on (`--baseline-from-ref`, `--fail-on-new-clones`). Near-copies are matched by syntax tree (`--similarity`), so renamed variables and one-sided edits still count.

## Use it in a repository

Add `.github/workflows/copy-check.yml`:

```yaml
name: Copy check

on:
  push:
  pull_request:

jobs:
  copy-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: matalvernaz/quality-gate@v1
```

`fetch-depth: 0` is required, because the check needs the earlier commit to compare with.

Every repository of Matt's can use it even though this one is private, because its Actions access is set to "repositories owned by matalvernaz".

## Run it before committing

On the homelab, run this from anywhere inside a repository:

```
~/bin/quality-check
```

It compares your working tree, uncommitted changes included, with the remote's default branch. It runs the same `check.sh` as CI, under a 1 GB memory cap.

## When it fails

Each `Clone found ... [NEW]` names two places. Either one of them is new, or one of them changed and the other didn't. Pull the shared part into one function, type or component that both places use, passing in whatever differs. If you were fixing a bug in one copy, make sure the fix reaches every place that uses it.

Don't raise a setting, add an ignore, or skip the check to get a change through.

## Settings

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

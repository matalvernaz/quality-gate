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
- Import and package lines don't count. Two files that use the same things have to name the same things, and there's nothing to share. This covers `import`, `from ... import`, `#include`, `using` and `use`, on one line or several. `require(...)` and re-exports still count, because they're ordinary code.
- Vendored and build folders are ignored. Everything in `.gitignore` is skipped too.

A repository can set any of these in its own `.jscpd.json`. A key set there wins over the default. Only do that for code that really isn't yours to merge, like generated sources or vendored copies:

```json
{
  "ignore": ["**/Generated/**", "**/node_modules/**"]
}
```

Setting `ignore` replaces the default ignore list, so include the default entries you still want.

## wait-for-runner

A second shared action, in its own folder, for a workflow with a machine of its own to fall back on. GitHub sometimes has no Mac to give. It leaves the job queued for 15 minutes or more, then ends it and fails the run, and `continue-on-error` doesn't prevent that. This action watches the job and says whether a machine took it, so a backup can take over first:

```yaml
build-mac:
  runs-on: macos-latest
  concurrency: { group: "mac-build-${{ github.run_id }}", cancel-in-progress: true }
  steps: &mac_steps
    ...

wait-for-mac:
  runs-on: ubuntu-latest
  permissions: { actions: read }
  outputs:
    found: ${{ steps.wait.outputs.found }}
  steps:
    - uses: matalvernaz/quality-gate/wait-for-runner@v1
      id: wait
      with: { job: build-mac }

build-mac-backup:
  needs: wait-for-mac
  if: ${{ needs.wait-for-mac.outputs.found == 'false' }}
  runs-on: [self-hosted, macOS, ARM64]
  concurrency: { group: "mac-build-${{ github.run_id }}", cancel-in-progress: true }
  steps: *mac_steps
```

- Both builds are in one concurrency group, so the backup cancels the first job as it starts. The two never build at the same time.
- A run where the backup took over ends as "cancelled", even though everything in it worked. GitHub sends no failure notice for that.
- A build that breaks on GitHub's machine fails the run and isn't tried again on the backup, which could hide a fault that shows on only one of them.
- If `build-mac` waits for other jobs, give `wait-for-mac` the same `needs`. Then both are skipped together when one of those fails, and so is the backup.
- It waits 11 minutes unless told otherwise (`minutes`).

Its tests run with `python3 -m unittest discover wait-for-runner`.

## Tests

`python3 -m unittest discover tests` runs the real copy check on small throwaway repositories. It takes about a minute.

## Versions

`v1` is a moving tag on the latest compatible release. jscpd itself is pinned in `check.sh`, as `JSCPD_VERSION`.

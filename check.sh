#!/usr/bin/env bash
# check.sh: fails when a change adds a copy of code that already exists in the repository, or edits one copy of a pair without the other,
# or when it makes an oversized function or file bigger (sizes.py).
# The quality-gate GitHub action runs it in CI, and ~/bin/quality-check runs the same file on the homelab before a commit.
# Problems that were already there and that the change leaves alone don't fail it: they're cleaned up when someone next touches them.

set -euo pipefail

# Settings. Each one can be set from the action's inputs or the environment; a repository's own .jscpd.json wins over the copy check's defaults.
jscpd_version="${JSCPD_VERSION:-5.4.4}"
lizard_version="${LIZARD_VERSION:-1.26.2}"
# About 8 to 10 lines of code. Shorter matches are mostly boilerplate that has no better home.
minimum_tokens="${QUALITY_GATE_MIN_TOKENS:-70}"
# Near-copies count too: a copy with renamed variables, or a pair where one side was edited and the other wasn't. 0.85 found the known copies in EchoFin with almost no false matches (2026-12-19).
similarity="${QUALITY_GATE_SIMILARITY:-0.85}"
# Programming languages only. Data, config and prose formats repeat legitimately.
formats="${QUALITY_GATE_FORMATS:-javascript,typescript,jsx,tsx,python,swift,kotlin,java,c,cpp,c-header,cpp-header,csharp,objectivec,go,rust,php,ruby,lua,dart,bash,powershell,css,scss,less,vue,svelte,sql}"
# jscpd also skips everything in .gitignore.
ignored="${QUALITY_GATE_IGNORE:-**/node_modules/**,**/vendor/**,**/Vendor/**,**/build/**,**/dist/**,**/Pods/**,**/.venv/**,**/venv/**,**/*.min.js,**/*.generated.*}"
# Import and package lines aren't copied code: two files that use the same things have to name the same things, and there's nothing to pull out and share. jscpd leaves out whatever these match.
# One pattern per way of writing an import. jscpd splits the list at commas, so a comma inside a pattern is written \x2c.
import_patterns=(
	# Kotlin, Java, Swift, Dart, Python's "import x", Go's single imports and one-line JavaScript imports, with any attribute in front (Swift's @testable)
	'(?m)^[ \t]*(@\w+(\([^)]*\))?[ \t]+)*(import|package)[ \t][^({\n]*$'
	# JavaScript and TypeScript imports with a list in braces, on one line or several
	"(?m)^[ \\t]*import\\s+[\\w\$*\\s{}\\x2c]*\\bfrom\\s*['\"][^'\"\\n]*['\"];?"
	# Python's "from x import y", with or without brackets over several lines
	'(?m)^[ \t]*from[ \t]+[\w.]+[ \t]+import[ \t]*(\([^)]*\)|[^(\n]*$)'
	# Go's bracketed list of imports
	'(?m)^import[ \t]*\([^)]*\)'
	# C, C++ and Objective-C
	'(?m)^[ \t]*#[ \t]*(include|import)\b.*$'
	# C#. "using var file = ..." is code, not an import, and doesn't match.
	'(?m)^[ \t]*(global[ \t]+)?using[ \t]+(static[ \t]+)?[\w.]+[ \t]*(=[ \t]*[\w.<>]+[ \t]*)?;'
	# Rust and PHP
	'(?m)^[ \t]*(pub(\([^)]*\))?[ \t]+)?use[ \t]+[\w:\\*\s{}\x2c]*;'
)
paths="${QUALITY_GATE_PATHS:-.}"
base="${QUALITY_GATE_BASE:-}"
gate_directory="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# How to run jscpd: an installed copy if one is given, otherwise the pinned version through npx
if [ -n "${JSCPD:-}" ]; then
	read -r -a jscpd_command <<< "$JSCPD"
else
	jscpd_command=(npx --yes "jscpd@${jscpd_version}")
fi

# Whether the repository's own .jscpd.json sets this key, in which case its value is used instead of the default here
config_sets() {
	local key="$1"
	if [ ! -f .jscpd.json ]; then
		return 1
	fi
	node -e 'const config = require(process.argv[1]); process.exit(process.argv[2] in config ? 0 : 1)' "$PWD/.jscpd.json" "$key"
}

# The commit whose code counts as "already there"
find_base() {
	# A pull request is compared with the branch it merges into
	if [ -n "${GITHUB_BASE_REF:-}" ]; then
		git merge-base HEAD "origin/${GITHUB_BASE_REF}"
		return
	fi
	# A push is compared with what the branch held before it, unless the branch is new
	local before="${GITHUB_EVENT_BEFORE:-}"
	if [ -n "$before" ] && [ "$before" != "0000000000000000000000000000000000000000" ] && git cat-file -e "${before}^{commit}" 2>/dev/null; then
		echo "$before"
		return
	fi
	# Otherwise (a new branch, or a run on the homelab) compare with the default branch on the remote, so uncommitted and unpushed work is all checked
	local default_branch
	default_branch="$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || true)"
	if [ -z "$default_branch" ]; then
		for candidate in origin/main origin/master; do
			if git rev-parse --verify --quiet "$candidate" > /dev/null; then
				default_branch="$candidate"
				break
			fi
		done
	fi
	if [ -z "$default_branch" ]; then
		echo "quality-gate: can't tell what to compare with. Set QUALITY_GATE_BASE to a commit or branch, or fetch origin's default branch." >&2
		exit 2
	fi
	git merge-base HEAD "$default_branch"
}

if [ -z "$base" ]; then
	base="$(find_base)"
fi

# Assemble the jscpd command: only new clones are listed, and only new clones fail the run
arguments=()
read -r -a path_list <<< "$paths"
arguments+=("${path_list[@]}")
arguments+=(--baseline-from-ref "$base" --new-only --fail-on-new-clones --reporters console --no-tips)
if ! config_sets minTokens; then
	arguments+=(--min-tokens "$minimum_tokens")
fi
if ! config_sets similarity; then
	arguments+=("--similarity=${similarity}")
fi
if ! config_sets format; then
	arguments+=(--format "$formats")
fi
if ! config_sets ignore; then
	arguments+=(--ignore "$ignored")
fi
if ! config_sets ignorePattern; then
	arguments+=(--ignore-pattern "$(IFS=,; echo "${import_patterns[*]}")")
fi

# The copy check
echo "quality-gate: looking for new copies compared with $(git rev-parse --short "$base")"
copy_status=0
"${jscpd_command[@]}" "${arguments[@]}" || copy_status=$?
if [ "$copy_status" -eq 1 ]; then
	echo
	echo "quality-gate: this change adds copied code."
	echo "Each \"Clone found [NEW]\" above is either a new copy of code that already exists, or a pair of copies where only one side was changed."
	echo "Pull the shared part into one function, type or component that both places use, passing in whatever differs, and if you fixed a bug in one copy, make sure the fix reaches every place that uses it."
	echo "Don't raise a setting or add an ignore to get past this. Copies are how fixes end up in one place and not the other."
fi

# The size check needs lizard: use the given python, or make a throwaway environment with the pinned version
python_command="${QUALITY_GATE_PYTHON:-}"
if [ -z "$python_command" ]; then
	environment="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/quality-gate-venv"
	if [ ! -x "$environment/bin/python" ]; then
		python3 -m venv "$environment"
		"$environment/bin/pip" install --quiet "lizard==${lizard_version}"
	fi
	python_command="$environment/bin/python"
fi
echo
echo "quality-gate: checking function and file sizes"
size_status=0
"$python_command" "$gate_directory/sizes.py" "$base" || size_status=$?

# Anything other than a pass (0) or a found problem (1) means a check itself broke, and that's reported as is
for status in "$copy_status" "$size_status"; do
	if [ "$status" -gt 1 ]; then
		exit "$status"
	fi
done
if [ "$copy_status" -ne 0 ] || [ "$size_status" -ne 0 ]; then
	exit 1
fi

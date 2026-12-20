"""sizes.py: fails a change that makes an oversized function or file bigger, or adds a new one that's already too big.

Run by check.sh after the copy check, in CI and through ~/bin/quality-check. Sizes are lizard's NLOC: lines of code, not counting comments or blank lines, so a well-commented file isn't penalised.
Functions and files that were already too big don't fail the check by being there. They fail it when a change makes them bigger, which is when the new code should go into its own function or type instead.
"""

import argparse
import difflib
import os
import subprocess
import sys
import tempfile

import lizard

# Limits from Matt's rules (shared memory feedback_code_structure.md, 2026-12-19). Every number is lines of code.
FUNCTION_LIMIT = 60
# A SwiftUI view's body is mostly a flat list of rows, so it gets a little more room.
VIEW_BODY_LIMIT = 80
FILE_LIMIT = 400
# A file already over the limit may still grow by this much in one change. A bug fix that needs a guard and a log line shouldn't have to wait for a split; a feature is bigger than this and belongs in its own type.
FILE_GROWTH_ALLOWANCE = 10
# Decision points (ifs, loops, cases) in one function. Above this a function is hard to follow by ear and hard to test.
COMPLEXITY_LIMIT = 15
# Above this, the parameters are really a type that hasn't been written yet.
PARAMETER_LIMIT = 6

# The languages lizard can measure, by file extension
MEASURED_EXTENSIONS = {
	".swift", ".kt", ".kts", ".java", ".py", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".c", ".h", ".cc", ".cpp", ".hpp", ".cxx",
	".cs", ".m", ".mm", ".go", ".rs", ".lua", ".php", ".rb", ".scala", ".gd", ".vue", ".sol", ".erl", ".zig",
}
# Folders that hold other people's code or generated code, matching check.sh's copy check defaults
IGNORED_FOLDERS = {"node_modules", "vendor", "Vendor", "build", "dist", "Pods", ".venv", "venv"}


def run_git(*arguments):
	"""Runs git in the current repository and returns its output as text."""
	return subprocess.run(["git", *arguments], check=True, capture_output=True, text=True).stdout


def changed_files(base):
	"""Files this change adds or edits, compared with the base commit, including untracked files that aren't ignored."""
	tracked = run_git("diff", "--name-only", "--diff-filter=AMR", base).splitlines()
	untracked = run_git("ls-files", "--others", "--exclude-standard").splitlines()
	measured = []
	for path in tracked + untracked:
		extension = os.path.splitext(path)[1].lower()
		parts = set(path.split("/"))
		if extension in MEASURED_EXTENSIONS and not parts & IGNORED_FOLDERS and os.path.isfile(path):
			measured.append(path)
	return sorted(set(measured))


def deleted_or_changed_at_base(base):
	"""Files that existed at the base and that this change edits, renames or deletes: where a moved function may have come from."""
	return run_git("diff", "--name-only", "--diff-filter=DMR", base).splitlines()


def measure(paths, labels):
	"""Measures every function in the given files. Returns (functions, file sizes), keyed by the label each path stands for."""
	functions = []
	file_sizes = {}
	for path in paths:
		label = labels.get(path, path)
		information = lizard.analyze_file(path)
		file_sizes[label] = information.nloc
		with open(path, errors="replace") as handle:
			source_lines = handle.read().splitlines()
		for function in information.function_list:
			functions.append({
				"file": label,
				"name": function.name,
				"long_name": function.long_name,
				"start": function.start_line,
				"code_lines": function.nloc,
				"complexity": function.cyclomatic_complexity,
				"parameters": function.parameter_count,
				# Its text without indentation, to tell apart functions that share a name when lines have moved
				"text": [line.strip() for line in source_lines[function.start_line - 1:function.end_line]],
			})
	return functions, file_sizes


def function_limit(function):
	"""The code-line limit that applies to this function."""
	if function["name"] == "body":
		return VIEW_BODY_LIMIT
	return FUNCTION_LIMIT


def text_likeness(earlier, current):
	"""How alike two functions' text is, from 0 (nothing shared) to 1 (the same lines)."""
	return difflib.SequenceMatcher(None, earlier["text"], current["text"], autojunk=False).ratio()


def find_earlier_version(function, current_functions, earlier_functions):
	"""The same function before this change: same file and signature first, then the same name in the same file, then the same signature anywhere the change touched, so a function moved to a new file during a split is still recognised."""
	for key in ("long_name", "name"):
		earlier_matches = [earlier for earlier in earlier_functions if earlier["file"] == function["file"] and earlier[key] == function[key]]
		if not earlier_matches:
			continue
		if len(earlier_matches) == 1:
			return earlier_matches[0]
		# Several functions in one file share the name, as every SwiftUI view's `body` does. Pair them in order while their number is unchanged.
		current_matches = [current for current in current_functions if current["file"] == function["file"] and current[key] == function[key]]
		if len(current_matches) == len(earlier_matches):
			position = next(index for index, current in enumerate(current_matches) if current is function)
			return earlier_matches[position]
		# Otherwise one was added or moved out, and the lines around it shifted, so position says little: pair with the one whose text is most alike.
		return max(earlier_matches, key=lambda earlier: (text_likeness(earlier, function), -abs(earlier["start"] - function["start"])))
	moved = [earlier for earlier in earlier_functions if earlier["name"] == function["name"] and earlier["long_name"] == function["long_name"]]
	if not moved:
		return None
	# A moved function is most likely the one of about its own size.
	return min(moved, key=lambda earlier: abs(earlier["code_lines"] - function["code_lines"]))


def problems_for(function, earlier):
	"""What's wrong with this function, compared with its earlier version. A function that was already over a limit only fails by getting worse."""
	found = []
	limit = function_limit(function)
	checks = [
		("code_lines", limit, "lines of code", "move part of it into its own function"),
		("complexity", COMPLEXITY_LIMIT, "decision points", "split the branches into smaller functions"),
		("parameters", PARAMETER_LIMIT, "parameters", "group them into a type"),
	]
	for key, maximum, unit, advice in checks:
		value = function[key]
		if value <= maximum:
			continue
		if earlier is not None and value <= earlier[key]:
			continue
		if earlier is None:
			found.append(f"{value} {unit}, over the limit of {maximum}: {advice}")
		else:
			found.append(f"{value} {unit}, up from {earlier[key]} (limit {maximum}): {advice}")
	return found


def main():
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	parser.add_argument("base", help="the commit whose code counts as already there")
	options = parser.parse_args()

	current_paths = changed_files(options.base)
	if not current_paths:
		print("sizes: no measurable files changed")
		return 0

	# Measure the files as they are now
	current_functions, current_sizes = measure(current_paths, {path: path for path in current_paths})

	# Measure the same files, and any the change touched or deleted, as they were at the base
	earlier_paths = sorted(set(current_paths) | set(path for path in deleted_or_changed_at_base(options.base) if os.path.splitext(path)[1].lower() in MEASURED_EXTENSIONS))
	with tempfile.TemporaryDirectory(prefix="quality-gate-sizes-") as scratch:
		labels = {}
		for path in earlier_paths:
			try:
				content = run_git("show", f"{options.base}:{path}")
			except subprocess.CalledProcessError:
				continue
			copy_path = os.path.join(scratch, path)
			os.makedirs(os.path.dirname(copy_path), exist_ok=True)
			with open(copy_path, "w") as handle:
				handle.write(content)
			labels[copy_path] = path
		earlier_functions, earlier_sizes = measure(list(labels), labels)

	failures = []
	for path in current_paths:
		size = current_sizes.get(path, 0)
		earlier_size = earlier_sizes.get(path)
		if size <= FILE_LIMIT:
			continue
		if earlier_size is None:
			failures.append(f"{path}: new file with {size} lines of code, over the limit of {FILE_LIMIT}. Split it by job into separate types and files.")
		elif size > earlier_size + FILE_GROWTH_ALLOWANCE and size > max(earlier_size, FILE_LIMIT):
			failures.append(f"{path}: {size} lines of code, up from {earlier_size}. Files over {FILE_LIMIT} can grow by {FILE_GROWTH_ALLOWANCE} at most: put the new code in its own type and file.")

	for function in current_functions:
		earlier = find_earlier_version(function, current_functions, earlier_functions)
		for problem in problems_for(function, earlier):
			failures.append(f"{function['file']}:{function['start']} {function['name']}: {problem}")

	if failures:
		print("sizes: this change makes code too big to follow.")
		for failure in failures:
			print(f"  {failure}")
		print("Code that was already over a limit is only flagged when a change makes it bigger. Don't work around this by raising a limit.")
		return 1
	print(f"sizes: {len(current_paths)} changed files within limits")
	return 0


if __name__ == "__main__":
	sys.exit(main())

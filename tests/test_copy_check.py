"""Tests for the copy check in check.sh: what it lets through and what it stops. Each one runs the real script, with the real jscpd, on a small throwaway repository.

Run with: python3 -m unittest discover tests

The first run downloads jscpd and lizard. JSCPD and QUALITY_GATE_PYTHON point it at copies that are already installed.
"""

import os
import pathlib
import subprocess
import tempfile
import unittest

CHECK = pathlib.Path(__file__).resolve().parent.parent / "check.sh"
COPY_FOUND = "this change adds copied code"
# Enough lines to be past the size at which a match counts as a copy, even in Go, where each line is a single token
IMPORT_COUNT = 80


def one_line_each(line):
	"""The same import line over and over, each naming a different thing."""
	return "\n".join(line.replace("NUMBER", str(number)) for number in range(IMPORT_COUNT))


def in_brackets(opening, line, closing):
	return "\n".join([opening, one_line_each(line), closing])


# The ways of writing imports that the check knows: a name, the file's extension, and a long run of them
IMPORTS = [
	("Kotlin", "kt", "package ca.cobd.sample\n\n" + one_line_each("import ca.cobd.things.ThingNUMBER")),
	("Java", "java", one_line_each("import static ca.cobd.things.ThingNUMBER.make;")),
	("Swift", "swift", one_line_each("@testable import ThingNUMBER")),
	("Python, whole modules", "py", one_line_each("import things.thingNUMBER as thingNUMBER")),
	("Python, names from a module", "py", one_line_each("from things.thingNUMBER import first, second")),
	("Python, in brackets", "py", in_brackets("from things import (", "    thingNUMBER,", ")")),
	("JavaScript, one line each", "js", one_line_each("import { first, secondNUMBER } from './thingNUMBER.js';")),
	("TypeScript, in braces", "ts", in_brackets("import type {", "  ThingNUMBER,", "} from './things';")),
	("C", "c", one_line_each('#include "thingNUMBER.h"')),
	("Objective-C", "m", one_line_each('#import "ThingNUMBER.h"')),
	("C#", "cs", one_line_each("using Things.ThingNUMBER;")),
	("Go", "go", in_brackets("import (", '\t"example.invalid/thingNUMBER"', ")")),
	("Rust, one line each", "rs", one_line_each("use crate::thingNUMBER::{First, Second};")),
	("Rust, in braces", "rs", in_brackets("pub use crate::things::{", "    ThingNUMBER,", "};")),
	("PHP", "php", "<?php\n" + one_line_each("use Things\\ThingNUMBER;")),
]

KOTLIN_FUNCTION = """fun total(prices: List<Int>, discount: Int): Int {
    var sum = 0
    for (price in prices) {
        if (price > discount) {
            sum += price - discount
        } else {
            sum += price
        }
    }
    val tax = sum * TAX_PERCENT / 100
    val shipping = if (sum > FREE_SHIPPING_FROM) 0 else SHIPPING
    println("sum $sum, tax $tax, shipping $shipping")
    return sum + tax + shipping
}"""

# Looks like an import at a glance, but it's code: C# opens a file or a connection this way
CSHARP_USING_CODE = one_line_each("        using var fileNUMBER = File.OpenRead(folder + names[NUMBER]);")


class Repository:
	"""A throwaway repository that the check runs in."""

	def __init__(self, folder):
		self.folder = pathlib.Path(folder)
		self._git("init", "--quiet")

	def _git(self, *arguments):
		# No hooks and no settings from whoever runs the tests
		command = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *arguments]
		subprocess.run(command, cwd=self.folder, check=True)

	def already_holds(self, name, text):
		(self.folder / name).write_text(text + "\n")
		self._git("add", name)
		self._git("commit", "--quiet", "-m", "Already there")

	def check_with(self, name, text):
		"""What the check says when a change adds this file."""
		(self.folder / name).write_text(text + "\n")
		environment = {**os.environ, "QUALITY_GATE_BASE": "HEAD"}
		return subprocess.run([str(CHECK)], cwd=self.folder, env=environment, capture_output=True, text=True)


class CopyCheckTest(unittest.TestCase):
	def _what_it_says(self, extension, already_there, added):
		"""What the check says about adding one file to a repository that holds the other."""
		with tempfile.TemporaryDirectory() as folder:
			repository = Repository(folder)
			repository.already_holds(f"First.{extension}", already_there)
			return repository.check_with(f"Second.{extension}", added)

	def _assert_copy_found(self, result):
		self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
		self.assertIn(COPY_FOUND, result.stdout)

	def test_two_files_that_import_the_same_things_are_not_a_copy(self):
		for language, extension, imports in IMPORTS:
			with self.subTest(language=language):
				result = self._what_it_says(extension, imports, imports)
				self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

	def test_copied_code_under_the_same_imports_is_still_a_copy(self):
		imports = one_line_each("import ca.cobd.things.ThingNUMBER")
		first = f"package ca.cobd.first\n\n{imports}\n\n{KOTLIN_FUNCTION}"
		second = f"package ca.cobd.second\n\n{imports}\n\n{KOTLIN_FUNCTION}"
		self._assert_copy_found(self._what_it_says("kt", first, second))

	def test_code_that_only_starts_like_an_import_is_still_a_copy(self):
		self._assert_copy_found(self._what_it_says("cs", CSHARP_USING_CODE, CSHARP_USING_CODE))


if __name__ == "__main__":
	unittest.main()

"""Tests for wait_for_runner.py. The job descriptions are what GitHub really answered on 2026-12-29, cut down to the fields it reads.

Run with: python3 -m unittest discover wait-for-runner
"""

import contextlib
import io
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

import wait_for_runner
from wait_for_runner import Clock, Standing, WaitProblem, got_a_machine, standing_of

QUEUED = {"name": "build-mac", "status": "queued", "conclusion": None, "runner_name": None}
RUNNING = {"name": "build-mac", "status": "in_progress", "conclusion": None, "runner_name": "GitHub Actions 1000012255"}
BROKE = {"name": "build-mac", "status": "completed", "conclusion": "failure", "runner_name": "GitHub Actions 1000012211"}
ABANDONED = {"name": "build-mac", "status": "completed", "conclusion": "cancelled", "runner_name": ""}
SKIPPED = {"name": "build-mac", "status": "completed", "conclusion": "skipped", "runner_name": None}
ANOTHER_JOB = {"name": "build", "status": "in_progress", "conclusion": None, "runner_name": "GitHub Actions 1000012247"}


class FakeTime:
	"""A clock that only moves when something sleeps."""

	def __init__(self):
		self.seconds = 0

	def clock(self):
		return Clock(now=lambda: self.seconds, sleep=self._sleep)

	def _sleep(self, seconds):
		self.seconds += seconds


def refused_with(code):
	return urllib.error.HTTPError("https://api.github.com", code, "", None, None)


class Answers:
	"""GitHub's answers, one per look. The last one repeats. An exception in the list is raised."""

	def __init__(self, *answers):
		self.answers = list(answers)

	def __call__(self):
		answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
		if isinstance(answer, Exception):
			raise answer
		return answer


class StandingTest(unittest.TestCase):
	def test_each_description_is_read_right(self):
		expected = [(QUEUED, Standing.WAITING), (RUNNING, Standing.TAKEN), (BROKE, Standing.TAKEN), (ABANDONED, Standing.GIVEN_UP), (SKIPPED, Standing.SKIPPED)]
		for job, standing in expected:
			with self.subTest(job=job):
				self.assertIs(standing_of(job), standing)


class WaitTest(unittest.TestCase):
	def setUp(self):
		self.time = FakeTime()

	def ask(self, *answers, minutes=11):
		with contextlib.redirect_stdout(io.StringIO()):
			return got_a_machine("build-mac", minutes, Answers(*answers), self.time.clock())

	def test_a_machine_that_comes_late_still_counts(self):
		self.assertTrue(self.ask([QUEUED], [QUEUED], [ANOTHER_JOB, RUNNING]))
		self.assertEqual(self.time.seconds, 30)

	def test_a_build_that_already_broke_had_a_machine(self):
		self.assertTrue(self.ask([BROKE]))

	def test_it_stops_waiting_when_the_minutes_run_out(self):
		self.assertFalse(self.ask([ANOTHER_JOB, QUEUED]))
		self.assertEqual(self.time.seconds, 11 * 60)

	def test_it_does_not_sit_out_the_minutes_once_github_gave_up(self):
		self.assertFalse(self.ask([QUEUED], [ABANDONED]))
		self.assertEqual(self.time.seconds, 15)

	def test_a_skipped_job_is_a_mistake_in_the_workflow(self):
		with self.assertRaisesRegex(WaitProblem, "skipped"):
			self.ask([SKIPPED])

	def test_a_job_that_is_not_there_is_a_mistake_and_not_a_missing_machine(self):
		with self.assertRaisesRegex(WaitProblem, "never had a job called 'build-mac'"):
			self.ask([ANOTHER_JOB])

	def test_a_hiccup_is_asked_again(self):
		self.assertTrue(self.ask(refused_with(502), urllib.error.URLError("no route"), TimeoutError(), [RUNNING]))

	def test_a_refusal_ends_it_and_names_the_permission(self):
		for code in (401, 403, 404):
			with self.subTest(code=code), self.assertRaisesRegex(WaitProblem, "actions: read"):
				self.ask(refused_with(code))
		self.assertEqual(self.time.seconds, 0)


class MainTest(unittest.TestCase):
	"""What the workflow sees: the output and the exit status."""

	def run_main(self, jobs):
		with tempfile.NamedTemporaryFile("r", encoding="utf-8") as outputs:
			settings = {"WATCHED_JOB": "build-mac", "PATIENCE_MINUTES": "0", "GITHUB_OUTPUT": outputs.name}
			with mock.patch.dict(os.environ, settings), mock.patch.object(wait_for_runner, "jobs_of_this_run", Answers(jobs)), contextlib.redirect_stdout(io.StringIO()) as said:
				return wait_for_runner.main(), outputs.read(), said.getvalue()

	def test_found(self):
		self.assertEqual(self.run_main([RUNNING])[:2], (0, "found=true\n"))

	def test_not_found(self):
		self.assertEqual(self.run_main([QUEUED])[:2], (0, "found=false\n"))

	def test_a_mistake_fails_the_job_and_gives_no_answer(self):
		status, output, said = self.run_main([ANOTHER_JOB])
		self.assertEqual((status, output), (1, ""))
		self.assertIn("::error::", said)


if __name__ == "__main__":
	unittest.main()

"""wait_for_runner.py: waits for GitHub to give another job of the same run a machine, and says whether it did.

GitHub sometimes has no Mac to give. It leaves the job queued for 15 minutes or more, then ends it and fails the run. A workflow that has a machine of its own to fall back on asks here first, and lets the backup job take over while the first one is still only queued.
Run by action.yml. README.md, "wait-for-runner", shows the jobs around it.
"""

import dataclasses
import enum
import json
import os
import sys
import time
import urllib.error
import urllib.request

SECONDS_BETWEEN_LOOKS = 15
SECONDS_IN_A_MINUTE = 60
REQUEST_TIMEOUT_SECONDS = 30
# Answers that another try won't change: the token isn't allowed to read the run, or the run isn't there.
REFUSALS = {401, 403, 404}


class WaitProblem(Exception):
	"""There is no telling whether the job got a machine, and waiting longer won't help."""


class Standing(enum.Enum):
	"""Where the watched job is on its way to a machine."""

	WAITING = "waiting"
	TAKEN = "taken"
	GIVEN_UP = "given up"
	SKIPPED = "skipped"


@dataclasses.dataclass
class Clock:
	"""The time and the waiting, so tests can run without either."""

	now: callable = time.monotonic
	sleep: callable = time.sleep


def standing_of(job):
	"""Reads where a job is from GitHub's description of it."""
	if job["conclusion"] == "skipped":
		return Standing.SKIPPED
	# A job that ends without ever getting a machine has an empty name here.
	if job["runner_name"] or job["status"] == "in_progress":
		return Standing.TAKEN
	if job["status"] == "completed":
		return Standing.GIVEN_UP
	return Standing.WAITING


def got_a_machine(name, minutes, list_jobs, clock):
	"""Watches the named job until a machine takes it, GitHub gives up on it, or the minutes run out. Returns whether a machine took it."""
	deadline = clock.now() + minutes * SECONDS_IN_A_MINUTE
	seen = False
	while True:
		job = next((job for job in _jobs_or_none(list_jobs) if job["name"] == name), None)
		if job is not None:
			seen = True
			standing = standing_of(job)
			if standing is Standing.SKIPPED:
				raise WaitProblem(f"The job {name!r} was skipped, so it isn't waiting for a machine. Give this job the same `needs` as that one.")
			if standing is not Standing.WAITING:
				return standing is Standing.TAKEN
		if clock.now() >= deadline:
			break
		clock.sleep(SECONDS_BETWEEN_LOOKS)
	if not seen:
		raise WaitProblem(f"This run never had a job called {name!r}. The name has to be the one the run shows.")
	return False


def _jobs_or_none(list_jobs):
	"""The run's jobs, or none when GitHub couldn't answer just now. The next look asks again."""
	try:
		return list_jobs()
	except urllib.error.HTTPError as error:
		if error.code in REFUSALS:
			raise WaitProblem(f"GitHub won't say how this run's jobs are doing (it answered {error.code}). The job needs `permissions: actions: read`.") from error
		print(f"GitHub answered {error.code}, asking again.", flush=True)
	except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as error:
		print(f"Couldn't ask GitHub ({error}), asking again.", flush=True)
	return []


def jobs_of_this_run():
	"""Asks GitHub for the jobs of the run this is part of."""
	settings = os.environ
	address = f"{settings['GITHUB_API_URL']}/repos/{settings['GITHUB_REPOSITORY']}/actions/runs/{settings['GITHUB_RUN_ID']}/attempts/{settings['GITHUB_RUN_ATTEMPT']}/jobs?per_page=100"
	request = urllib.request.Request(address, headers={"Authorization": f"Bearer {settings['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
	with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as answer:
		return json.load(answer)["jobs"]


def main():
	name = os.environ["WATCHED_JOB"]
	minutes = float(os.environ["PATIENCE_MINUTES"])
	try:
		found = got_a_machine(name, minutes, jobs_of_this_run, Clock())
	except WaitProblem as problem:
		print(f"::error::{problem}")
		return 1
	if found:
		print(f"A machine took {name}.")
	else:
		print(f"::notice::GitHub had no machine for {name}, so the backup takes over.")
	with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
		outputs.write(f"found={'true' if found else 'false'}\n")
	return 0


if __name__ == "__main__":
	sys.exit(main())

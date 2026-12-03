"""Deterministic initial commits for trusted, newly materialized educational repos."""
import os
import subprocess


def initial_commit(destination, paths, message):
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "Synthetic Environment", "GIT_AUTHOR_EMAIL": "synthetic@example.invalid",
           "GIT_COMMITTER_NAME": "Synthetic Environment", "GIT_COMMITTER_EMAIL": "synthetic@example.invalid",
           "GIT_AUTHOR_DATE": "2026-12-03T00:00:00+00:00", "GIT_COMMITTER_DATE": "2026-12-03T00:00:00+00:00"}
    def git(*args):
        return subprocess.check_output(["git", "-c", "core.hooksPath=" + os.devnull,
                                        "-c", "commit.gpgsign=false", *args], cwd=destination,
                                       env=env, stderr=subprocess.PIPE).decode().strip()
    git("init", "--initial-branch=main", "--object-format=sha1")
    git("config", "core.autocrlf", "false")
    git("add", "--", *sorted(paths))
    git("commit", "-m", message)
    return git("rev-parse", "HEAD")

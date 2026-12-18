"""Merge only a tested, GitHub-signed Dependabot version bump."""

import json
import os
import re
import subprocess
from pathlib import Path

ALPINE = re.compile(r"FROM alpine:(\d+)\.(\d+)(?:\.(\d+))?@sha256:[a-f0-9]{64}")
ACTION = re.compile(r"( +(?:- )?uses: [\w.-]+/[\w./-]+)@[a-f0-9]{40} # v(\d+)\.(\d+)\.(\d+)")


def version(match):
    return tuple(int(part or 0) for part in match.groups()[-2:])


def eligible(files):
    for file in files:
        path = file["filename"]
        if path == "Dockerfile":
            pattern = ALPINE
        elif path.startswith(".github/workflows/") and path.endswith(".yml"):
            pattern = ACTION
        else:
            return False
        patch = file.get("patch", "").splitlines()
        old = [line[1:] for line in patch if line.startswith("-")]
        new = [line[1:] for line in patch if line.startswith("+")]
        if (file["status"] != "modified" or not old or len(old) != len(new)
                or len(old) + len(new) != file["changes"]):
            return False
        for before, after in zip(old, new):
            a, b = pattern.fullmatch(before), pattern.fullmatch(after)
            if not a or not b or a.groups()[:-2] != b.groups()[:-2]:
                return False
            if version(a) > version(b):
                return False
    return bool(files)


def api(path, *args):
    result = subprocess.check_output(
        ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}", *args])
    return json.loads(result)


def main():
    run = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["workflow_run"]
    if len(run["pull_requests"]) != 1:
        return
    number = run["pull_requests"][0]["number"]
    pr = api(f"pulls/{number}")
    sha = run["head_sha"]
    if (pr["user"]["login"] != "dependabot[bot]" or pr["state"] != "open"
            or pr["draft"] or pr["base"]["ref"] != "master"
            or pr["head"]["sha"] != sha or pr["commits"] != 1
            or pr["head"]["repo"]["full_name"] != os.environ["GITHUB_REPOSITORY"]):
        return
    commit = api(f"commits/{sha}")
    if (not commit["commit"]["verification"]["verified"]
            or (commit["author"] or {}).get("login") != "dependabot[bot]"
            or (commit["committer"] or {}).get("login") != "web-flow"
            or [p["sha"] for p in commit["parents"]] != [pr["base"]["sha"]]
            or len(commit["files"]) != pr["changed_files"]
            or not eligible(commit["files"])):
        print(f"PR #{number} requires manual review or a rebase.")
        return
    result = api(f"pulls/{number}/merge", "--method", "PUT",
                 "-f", f"sha={sha}", "-f", "merge_method=squash")
    if not result["merged"]:
        raise RuntimeError(result["message"])
    subprocess.run(["gh", "workflow", "run", "build.yml", "--ref", "master",
                    "-f", "publish_latest=true"], check=True)


if __name__ == "__main__":
    main()

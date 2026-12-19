#!/usr/bin/env python3
"""Re-apply the fork's small patches to the upstream-owned workflow files.

Upstream owns everything under .github/workflows/ and keeps editing it, so the
fork never edits those files by hand: the Sync Upstream workflow takes
upstream's copies and then runs this script, which keeps two small divergences
alive across upstream edits instead of turning every sync into a merge conflict.

publish.yml: every job gets an `if:` guard naming the upstream repo, making the
whole workflow a no-op in the fork (it has no DOCKERHUB_* secrets and publishes
its own image from build-gpu.yml instead).

test.yml: the concurrency group gains `github.workflow`. A called workflow sees
the CALLER's `github.workflow` (GitHub's documented behaviour), so without it
the standalone Test run on a push to main and the Test job that build-gpu.yml
calls share one group - and GitHub cancels the in-flight build's test job when
the other run enters the group, leaving the image build dead and `latest` stale.
"""

from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
PUBLISH = WORKFLOWS / "publish.yml"
TEST = WORKFLOWS / "test.yml"

GUARD = "if: github.repository_owner == 'OHF-Voice'"
NOTE = "    # Fork policy: upstream only; re-applied by script/fork_policy.py."

TEST_GROUP = "  group: test-${{ github.event_name }}-${{ github.ref }}"
TEST_GROUP_FORK = (
    "  group: test-${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}"
)


def is_job_key(line: str) -> bool:
    """True for a `  job-id:` line (a mapping key directly under `jobs:`)."""
    if not line.startswith("  ") or line.startswith("   ") or not line.endswith(":"):
        return False
    name = line.strip()[:-1]
    return bool(name) and name.replace("-", "").replace("_", "").isalnum()


def patch_publish() -> None:
    """Guard every job in publish.yml on the repository owner."""
    lines = PUBLISH.read_text(encoding="utf-8").splitlines()
    try:
        jobs_at = lines.index("jobs:")
    except ValueError:
        raise SystemExit(f"{PUBLISH}: no top-level `jobs:` key")

    job_keys: list[int] = []
    for index in range(jobs_at + 1, len(lines)):
        line = lines[index]
        if line.strip() and not line.startswith(" "):
            break  # next top-level key; jobs: ended
        if is_job_key(line):
            job_keys.append(index)

    added = 0
    # Insert bottom-up so earlier indices stay valid.
    for index in reversed(job_keys):
        # The guard goes above the job's own comments, so a re-run finds it in
        # the first line of actual config and leaves the file alone.
        nxt = index + 1
        while nxt < len(lines) and (
            not lines[nxt].strip() or lines[nxt].lstrip().startswith("#")
        ):
            nxt += 1
        if nxt < len(lines) and GUARD in lines[nxt]:
            continue

        if nxt < len(lines) and lines[nxt].lstrip().startswith("if:"):
            # Upstream added its own condition: ours replaces it, because two
            # `if:` keys in one mapping is invalid YAML and this job must not
            # run in the fork at all.
            lines[nxt : nxt + 1] = [NOTE, "    " + GUARD]
        else:
            lines[index + 1 : index + 1] = [NOTE, "    " + GUARD]
        added += 1

    PUBLISH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"publish.yml: {added} job guard(s) added")


def patch_test() -> None:
    """Scope test.yml's concurrency group to the workflow that is running."""
    lines = TEST.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.startswith("  group: test-") and "github.workflow" in line:
            print("test.yml: concurrency group already fork-scoped")
            return
        if line == TEST_GROUP:
            lines[index] = TEST_GROUP_FORK
            TEST.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print("test.yml: concurrency group scoped to the calling workflow")
            return

    # Upstream restructured the concurrency block. Leave the file alone (the
    # sync must not fail over this) but say so, because builds can be cancelled.
    print(
        "::warning file=.github/workflows/test.yml::concurrency group line "
        f"`{TEST_GROUP.strip()}` not found; left unchanged"
    )


def main() -> None:
    patch_publish()
    patch_test()


if __name__ == "__main__":
    main()

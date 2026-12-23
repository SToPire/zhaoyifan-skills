#!/usr/bin/env python3
"""Git-backed archive synchronization for stateless paper-radar runs."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def run_git(args: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = ["git"] + args
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, text=True, capture_output=True, check=check)


def cmd_pull(args: argparse.Namespace) -> int:
    dest = Path(args.dest).resolve()
    if dest.exists():
        if args.fresh:
            shutil.rmtree(dest)
        elif (dest / ".git").exists():
            run_git(["fetch", "--depth", "1", "origin", args.branch], cwd=dest)
            run_git(["checkout", args.branch], cwd=dest)
            run_git(["reset", "--hard", f"origin/{args.branch}"], cwd=dest)
            print(str(dest))
            return 0
        else:
            raise SystemExit(f"destination exists and is not a git repo: {dest}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    # Try gh repo clone first if repo looks like owner/name, else git clone
    repo = args.repo
    if "://" not in repo and not repo.startswith("git@") and "/" in repo:
        url = f"https://github.com/{repo}.git"
    else:
        url = repo

    res = run_git(["clone", "--depth", "1", "--branch", args.branch, url, str(dest)], check=False)
    if res.returncode != 0:
        # Fallback to gh repo clone (handles gh auth cleanly)
        gh_res = subprocess.run(
            ["gh", "repo", "clone", repo, str(dest), "--", "--depth", "1", "--branch", args.branch],
            text=True,
            capture_output=True,
            check=False,
        )
        if gh_res.returncode != 0:
            sys.stderr.write(res.stderr + "\n" + gh_res.stderr + "\n")
            return 1
    print(str(dest))
    return 0


def cmd_push(args: argparse.Namespace) -> int:
    repo_dir = Path(args.repo_dir).resolve()
    if not (repo_dir / ".git").exists():
        raise SystemExit(f"not a git repository: {repo_dir}")

    subdir = args.subdir.strip("/")
    target = repo_dir / subdir if subdir else repo_dir
    if not target.exists():
        raise SystemExit(f"subdir does not exist: {target}")

    run_git(["add", "--", subdir if subdir else "."], cwd=repo_dir)
    diff = run_git(["diff", "--cached", "--name-only"], cwd=repo_dir)
    staged = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
    if not staged:
        print("NO_CHANGES")
        return 0

    if args.dry_run:
        print("DRY_RUN_STAGED:")
        for f in staged:
            print(f"  {f}")
        run_git(["reset", "HEAD", "--", subdir if subdir else "."], cwd=repo_dir)
        return 0

    run_git(["commit", "-m", args.message], cwd=repo_dir)

    for attempt in range(2):
        push_res = run_git(["push", "origin", args.branch], cwd=repo_dir, check=False)
        if push_res.returncode == 0:
            rev = run_git(["rev-parse", "--short", "HEAD"], cwd=repo_dir).stdout.strip()
            print(f"PUSHED {rev} ({len(staged)} files)")
            return 0
        if attempt == 0:
            rebase_res = run_git(["pull", "--rebase", "origin", args.branch], cwd=repo_dir, check=False)
            if rebase_res.returncode != 0:
                sys.stderr.write(f"push failed and rebase failed:\n{push_res.stderr}\n{rebase_res.stderr}\n")
                return 1
        else:
            sys.stderr.write(f"push failed after retry:\n{push_res.stderr}\n")
            return 1
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Git-backed paper-radar archive.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pull = sub.add_parser("pull", help="Clone or refresh archive checkout")
    p_pull.add_argument("--repo", required=True, help="GitHub slug (owner/repo) or Git URL")
    p_pull.add_argument("--dest", required=True, help="Local checkout directory")
    p_pull.add_argument("--branch", default="main")
    p_pull.add_argument("--fresh", action="store_true", help="Delete and re-clone if dest exists")
    p_pull.set_defaults(func=cmd_pull)

    p_push = sub.add_parser("push", help="Commit and push report + state atomically")
    p_push.add_argument("--repo-dir", required=True, help="Local archive checkout directory")
    p_push.add_argument("--subdir", default="paper-radar", help="Subdirectory to stage and commit")
    p_push.add_argument("--branch", default="main")
    p_push.add_argument("--message", required=True, help="Git commit message")
    p_push.add_argument("--dry-run", action="store_true", help="Show staged files without committing or pushing")
    p_push.set_defaults(func=cmd_push)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

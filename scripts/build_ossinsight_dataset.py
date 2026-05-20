#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Build RepoLaunch dataset.jsonl from OSSInsight trending repositories.

Output record format:
{
  "instance_id": "oss_python_001_owner_repo",
  "repo": "owner/repo",
  "base_commit": "<sha>",
  "language": "Python",
  "problem_statement": "HostRuntime setup test"
}

Default: JavaScript / TypeScript / Java / Python, top 100 each, period=past_3_months.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

OSS_API = "https://api.ossinsight.io/v1/trends/repos/"
DEFAULT_LANGUAGES = ["JavaScript", "TypeScript", "Java", "Python"]


def slugify(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = re.sub(r"_+", "_", s)
    return s.strip("_")


def get_json(url: str, timeout: int = 30, retries: int = 4) -> dict[str, Any]:
    last_err: Exception | None = None
    for i in range(retries):
        try:
            req = Request(url, headers={"Accept": "application/json", "User-Agent": "repolaunch-dataset-builder"})
            with urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            if i < retries - 1:
                time.sleep(1.5 * (2 ** i))
    raise RuntimeError(f"GET failed: {url}: {last_err}")


def normalize_owner_repo(v: str) -> str | None:
    v = v.strip()
    m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s#?]+)", v)
    if m:
        return f"{m.group(1)}/{m.group(2).removesuffix('.git')}"
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", v):
        return v.removesuffix(".git")
    return None


def extract_owner_repo(row: dict[str, Any]) -> str:
    # Known/possible OSSInsight field names. Kept broad to tolerate API changes.
    direct_keys = [
        "full_name", "repo_full_name", "repository", "owner_repo", "name_with_owner", "repo", "repo_name",
    ]
    url_keys = ["html_url", "repo_url", "url", "repository_url"]

    for k in direct_keys:
        v = row.get(k)
        if isinstance(v, str):
            r = normalize_owner_repo(v)
            if r:
                return r

    for k in url_keys:
        v = row.get(k)
        if isinstance(v, str):
            r = normalize_owner_repo(v)
            if r:
                return r

    owner = None
    name = None
    for k in ["owner", "owner_login", "repo_owner", "owner_name", "org"]:
        v = row.get(k)
        if isinstance(v, str) and v.strip():
            owner = v.strip()
            break
    for k in ["name", "repository_name"]:
        v = row.get(k)
        if isinstance(v, str) and v.strip():
            name = v.strip().removesuffix(".git")
            break
    if owner and name:
        return f"{owner}/{name}"

    raise ValueError(f"Cannot extract owner/repo. keys={list(row.keys())}, row={row}")


def fetch_oss_repos(language: str, period: str, top_n: int, raw_dir: Path) -> list[str]:
    url = OSS_API + "?" + urlencode({"period": period, "language": language})
    data = get_json(url)
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / f"{slugify(language)}_{period}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    rows = data.get("data", {}).get("rows", [])
    if not isinstance(rows, list):
        raise RuntimeError(f"Unexpected OSSInsight response for {language}: data.rows is not list")

    repos: list[str] = []
    seen: set[str] = set()
    for row in rows:
        repo = extract_owner_repo(row)
        if repo not in seen:
            seen.add(repo)
            repos.append(repo)
        if len(repos) >= top_n:
            break
    return repos


def git_ls_remote_head(repo: str, timeout: int = 60) -> str:
    url = f"https://github.com/{repo}.git"
    cp = subprocess.run(
        ["git", "ls-remote", url, "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.strip() or cp.stdout.strip())
    line = cp.stdout.strip().splitlines()[0]
    sha = line.split()[0]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError(f"Unexpected ls-remote output: {cp.stdout!r}")
    return sha


def make_record(language: str, rank: int, repo: str, sha: str, period: str) -> dict[str, str]:
    owner, name = repo.split("/", 1)
    return {
        "instance_id": f"oss_{slugify(language)}_{rank:03d}_{slugify(owner)}_{slugify(name)}",
        "repo": repo,
        "base_commit": sha,
        "language": language,
        "problem_statement": f"HostRuntime setup test for OSSInsight trending {language} repo. period={period}, rank={rank}.",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data/github_runs/dataset.jsonl"))
    ap.add_argument("--period", default="past_3_months")
    ap.add_argument("--languages", nargs="+", default=DEFAULT_LANGUAGES)
    ap.add_argument("--top-n", type=int, default=100)
    ap.add_argument("--sleep", type=float, default=0.15)
    ap.add_argument("--allow-partial", action="store_true")
    args = ap.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    raw_dir = args.out.parent / "raw_ossinsight"

    all_records: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []

    for language in args.languages:
        print(f"[INFO] Fetching OSSInsight: language={language}, period={args.period}", file=sys.stderr)
        try:
            repos = fetch_oss_repos(language, args.period, args.top_n, raw_dir)
        except Exception as e:
            raise RuntimeError(f"OSSInsight fetch failed for {language}: {e}") from e

        if len(repos) < args.top_n and not args.allow_partial:
            raise RuntimeError(
                f"Only got {len(repos)} repos for {language}; expected {args.top_n}. "
                f"Use --allow-partial to continue. Raw response saved under {raw_dir}."
            )

        for rank, repo in enumerate(repos[: args.top_n], start=1):
            print(f"[INFO] Resolve HEAD {language} #{rank:03d}: {repo}", file=sys.stderr)
            try:
                sha = git_ls_remote_head(repo)
                all_records.append(make_record(language, rank, repo, sha, args.period))
            except Exception as e:
                errors.append({"language": language, "rank": str(rank), "repo": repo, "error": str(e)})
                print(f"[WARN] Skip {repo}: {e}", file=sys.stderr)
            time.sleep(args.sleep)

    with args.out.open("w", encoding="utf-8") as f:
        for r in all_records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    if errors:
        err_path = args.out.with_suffix(".errors.json")
        err_path.write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[WARN] {len(errors)} repos failed; see {err_path}", file=sys.stderr)

    print(f"[DONE] wrote {len(all_records)} records to {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()

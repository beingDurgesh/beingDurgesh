#!/usr/bin/env python3
"""Refresh the profile card from GitHub's APIs.

The card shows:

    repos / contributed repos / stars / followers   GraphQL
    all-time commits / pull requests                REST search
    current and best contribution streak            GraphQL calendar
    profile views                                   komarev badge

The script rewrites the text nodes in dark_mode.svg and light_mode.svg, then
stores the last good values in cache/stats.json.  In CI a failed core query
exits non-zero and leaves the card untouched, so the "updated" footer never
claims fresh data when the numbers are stale.

Usage:
    python update.py
    python update.py --offline
    python update.py --allow-partial
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import requests
from lxml import etree

from card_config import DEFAULT_USER, DEFAULTS, IST, STAT_LAYOUT, STATS_FILE, SVGS

USER = os.environ.get("PROFILE_USER", DEFAULT_USER).strip()
TOKEN = (os.environ.get("ACCESS_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
CI = os.environ.get("CI", "").lower() == "true"
UA = f"{USER}-profile-card"

REST = "https://api.github.com"
GRAPHQL_URL = f"{REST}/graphql"
VIEWS_URL = f"https://komarev.com/ghpvc/?username={USER}&style=flat-square&label=VISITORS"

PROFILE_QUERY = """
query Profile($login: String!) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    repositoriesContributedTo(first: 1, privacy: PUBLIC, includeUserRepositories: false) {
      totalCount
    }
    repositories(first: 100, privacy: PUBLIC, ownerAffiliations: OWNER, orderBy: {field: NAME, direction: ASC}) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes { stargazerCount }
    }
  }
}
"""

REPOS_QUERY = """
query Repos($login: String!, $after: String) {
  user(login: $login) {
    repositories(first: 100, after: $after, privacy: PUBLIC, ownerAffiliations: OWNER, orderBy: {field: NAME, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes { stargazerCount }
    }
  }
}
"""

CONTRIBUTIONS_QUERY = """
query Contributions($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_stats() -> dict:
    stats = dict(DEFAULTS)
    if STATS_FILE.exists():
        stats.update(json.loads(STATS_FILE.read_text(encoding="utf-8")))
    return stats


def save_stats(stats: dict) -> None:
    STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATS_FILE.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"Accept": "application/vnd.github+json", "User-Agent": UA})
    if TOKEN:
        session.headers["Authorization"] = f"bearer {TOKEN}"
    return session


def request(session: requests.Session, method: str, url: str, **kwargs) -> requests.Response:
    """GET/POST with a small retry budget for transient GitHub failures."""
    last_error = "unknown error"
    for attempt in range(3):
        try:
            response = session.request(method, url, timeout=45, **kwargs)
        except requests.RequestException as exc:
            last_error = str(exc)
        else:
            if response.status_code in (500, 502, 503, 504):
                last_error = f"HTTP {response.status_code}"
            elif response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0":
                raise RuntimeError("GitHub rate limit exceeded")
            else:
                response.raise_for_status()
                return response
        if attempt < 2:
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{method} {url} failed: {last_error}")


def graphql(session: requests.Session, query: str, variables: dict) -> dict:
    response = request(session, "POST", GRAPHQL_URL, json={"query": query, "variables": variables})
    payload = response.json()
    if payload.get("errors"):
        messages = "; ".join(str(error.get("message", error)) for error in payload["errors"])
        raise RuntimeError(f"GraphQL: {messages}")
    return payload["data"]


def fetch_profile(session: requests.Session) -> dict:
    data = graphql(session, PROFILE_QUERY, {"login": USER})["user"]
    first_page = data["repositories"]
    total_repos = int(first_page["totalCount"])
    nodes = list(first_page["nodes"])
    page = first_page

    while page["pageInfo"]["hasNextPage"]:
        cursor = page["pageInfo"]["endCursor"]
        page = graphql(session, REPOS_QUERY, {"login": USER, "after": cursor})["user"]["repositories"]
        nodes.extend(page["nodes"])

    return {
        "repos": total_repos,
        "stars": sum(int(node["stargazerCount"]) for node in nodes),
        "followers": int(data["followers"]["totalCount"]),
        "contributed": int(data["repositoriesContributedTo"]["totalCount"]),
        "created_at": data["createdAt"],
    }


def fetch_public_profile(session: requests.Session) -> dict:
    """Unauthenticated fallback used for local runs without a PAT."""
    user = request(session, "GET", f"{REST}/users/{USER}").json()
    repos: list[dict] = []
    page = 1
    while True:
        batch = request(
            session,
            "GET",
            f"{REST}/users/{USER}/repos",
            params={"per_page": 100, "page": page, "type": "owner"},
        ).json()
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    return {
        "repos": int(user["public_repos"]),
        "stars": sum(int(repo.get("stargazers_count", 0)) for repo in repos),
        "followers": int(user["followers"]),
        "contributed": None,
        "created_at": user["created_at"],
    }


def fetch_contributions(session: requests.Session, created_at: str) -> dict:
    created = datetime.fromisoformat(created_at.replace("Z", "+00:00")).date()
    now_ist = datetime.now(IST)
    today = now_ist.date()
    now_utc = datetime.now(timezone.utc)
    days: dict[date, int] = {}

    for year in range(created.year, today.year + 1):
        start = created if year == created.year else date(year, 1, 1)
        end = today if year == today.year else date(year, 12, 31)
        start_dt = datetime.combine(start, dtime.min, tzinfo=timezone.utc)
        end_dt = now_utc if year == today.year else datetime.combine(end, dtime(23, 59, 59), tzinfo=timezone.utc)

        weeks = graphql(
            session,
            CONTRIBUTIONS_QUERY,
            {
                "login": USER,
                "from": start_dt.isoformat().replace("+00:00", "Z"),
                "to": end_dt.isoformat().replace("+00:00", "Z"),
            },
        )["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]

        for week in weeks:
            for day in week["contributionDays"]:
                day_date = date.fromisoformat(day["date"])
                if start <= day_date <= end:
                    days[day_date] = int(day["contributionCount"])

    active = sorted(day for day, count in days.items() if count > 0)
    best = 0
    run = 0
    previous: date | None = None
    for day in active:
        if previous is not None and (day - previous).days == 1:
            run += 1
        else:
            run = 1
        best = max(best, run)
        previous = day

    cursor = today if days.get(today, 0) > 0 else today - timedelta(days=1)
    current = 0
    while days.get(cursor, 0) > 0:
        current += 1
        cursor -= timedelta(days=1)

    return {
        "streak": current,
        "best_streak": best,
        "contributions": sum(days.values()),
    }


def fetch_search_count(session: requests.Session, kind: str) -> int:
    if kind == "commits":
        url = f"{REST}/search/commits"
        query = f"author:{USER}"
    else:
        url = f"{REST}/search/issues"
        query = f"author:{USER} type:pr"
    payload = request(session, "GET", url, params={"q": query, "per_page": 1}).json()
    return int(payload["total_count"])


def fetch_views() -> int:
    response = requests.get(VIEWS_URL, headers={"User-Agent": UA}, timeout=30)
    response.raise_for_status()
    numbers = re.findall(r">([\d,]{1,12})<", response.text)
    if numbers:
        return int(numbers[-1].replace(",", ""))
    match = re.search(r"<title>[^<]*?([\d,]+)</title>", response.text)
    if match:
        return int(match.group(1).replace(",", ""))
    raise RuntimeError("could not read the view counter")


def dots_for(field_id: str, value: str) -> str:
    prefix, end = STAT_LAYOUT[field_id]
    return "." * max(1, end - prefix - 1 - len(value))


def format_values(stats: dict) -> dict[str, str]:
    return {
        "repo_data": str(stats["repos"]),
        "contrib_data": str(stats["contributed"]),
        "star_data": str(stats["stars"]),
        "commit_data": str(stats["commits"]),
        "follower_data": str(stats["followers"]),
        "pr_data": str(stats["prs"]),
        "views_data": f"{stats['views']:,}",
        "streak_data": f"{stats['streak']} days",
        "best_streak": f"{stats['best_streak']} days",
        "updated_data": stats["updated"],
    }


def render_svg(path: Path, values: dict[str, str]) -> bytes:
    tree = etree.parse(str(path), etree.XMLParser(remove_blank_text=False))
    root = tree.getroot()

    for field_id, value in values.items():
        nodes = root.xpath(f'.//*[@id="{field_id}"]')
        if not nodes:
            raise RuntimeError(f"{path.name}: missing #{field_id}")
        nodes[0].text = value

    for field_id in STAT_LAYOUT:
        dots_id = f"{field_id}_dots"
        nodes = root.xpath(f'.//*[@id="{dots_id}"]')
        if not nodes:
            raise RuntimeError(f"{path.name}: missing #{dots_id}")
        nodes[0].text = dots_for(field_id, values[field_id])

    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8", pretty_print=False)


def update_card(stats: dict) -> None:
    values = format_values(stats)
    for field_id in STAT_LAYOUT:
        prefix, end = STAT_LAYOUT[field_id]
        if end - prefix - 1 - len(values[field_id]) < 1:
            warn(f"{field_id} value {values[field_id]!r} is wider than its dotted leader")

    rendered = [(path, render_svg(path, values)) for path in SVGS]
    for path, payload in rendered:
        path.write_bytes(payload)


def print_summary(stats: dict) -> None:
    print(
        f"updated {stats['updated']} | "
        f"repos {stats['repos']} ({stats['contributed']} contributed) | "
        f"stars {stats['stars']} | commits {stats['commits']} | "
        f"followers {stats['followers']} | PRs {stats['prs']} | "
        f"views {stats['views']:,} | streak {stats['streak']} / best {stats['best_streak']}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="use cache/stats.json without network calls")
    parser.add_argument("--allow-partial", action="store_true", help="keep cached values when a query fails")
    args = parser.parse_args()

    stats = load_stats()

    if args.offline:
        stats["updated"] = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
        update_card(stats)
        save_stats(stats)
        print_summary(stats)
        return

    if CI and not TOKEN:
        fail("ACCESS_TOKEN is not set. Add it under Settings > Secrets and variables > Actions.")

    session = make_session()
    required = bool(TOKEN) and not args.allow_partial

    try:
        profile = fetch_profile(session) if TOKEN else fetch_public_profile(session)
    except Exception as exc:
        if required or CI:
            fail(f"could not read the GitHub profile: {exc}")
        warn(f"keeping cached profile numbers: {exc}")
        profile = None

    if profile:
        stats["repos"] = int(profile["repos"])
        stats["stars"] = int(profile["stars"])
        stats["followers"] = int(profile["followers"])
        if profile.get("contributed") is not None:
            stats["contributed"] = int(profile["contributed"])
        if profile.get("created_at"):
            stats["created_at"] = profile["created_at"]
        print(
            f"profile: {stats['repos']} repos, {stats['stars']} stars, "
            f"{stats['followers']} followers, {stats['contributed']} contributed"
        )

    if TOKEN:
        try:
            streak = fetch_contributions(session, stats.get("created_at", DEFAULTS["created_at"]))
        except Exception as exc:
            if required or CI:
                fail(f"could not read the contribution calendar: {exc}")
            warn(f"keeping cached streak: {exc}")
        else:
            stats.update(streak)
            print(f"streak: {stats['streak']} current, {stats['best_streak']} best")

    for key, kind in (("commits", "commits"), ("prs", "pr")):
        try:
            stats[key] = fetch_search_count(session, kind)
        except Exception as exc:
            warn(f"keeping cached {key}: {exc}")

    try:
        stats["views"] = fetch_views()
    except Exception as exc:
        warn(f"keeping cached views: {exc}")

    stats["updated"] = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    update_card(stats)
    save_stats(stats)
    print_summary(stats)


if __name__ == "__main__":
    main()

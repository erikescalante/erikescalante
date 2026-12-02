#!/usr/bin/env python3
"""Generate dark and light terminal-style GitHub stats SVGs for the profile README."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

WIDTH = 880
HEIGHT = 336
FONT_FAMILY = (
    "'JetBrains Mono', 'Fira Code', 'SFMono-Regular', Consolas, "
    "'Liberation Mono', Menlo, monospace"
)

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "bg": "#11161d",
        "surface": "#161b22",
        "border": "#30363d",
        "divider": "#21262d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "green": "#3fb950",
        "blue": "#58a6ff",
        "light_blue": "#79c0ff",
        "purple": "#d2a8ff",
        "yellow": "#e3b341",
        "orange": "#ffa657",
        "heatmap": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
        "heatmap_empty_stroke": "#21262d",
        "lang_colors": {
            "C#": "#9568F5",
            "JavaScript": "#e3b341",
            "TypeScript": "#58a6ff",
            "HTML": "#ffa657",
            "CSS": "#79c0ff",
            "Python": "#3fb950",
            "SQL": "#79c0ff",
            "TSQL": "#79c0ff",
            "PLpgSQL": "#79c0ff",
            "Shell": "#3fb950",
            "Java": "#ffa657",
            "C": "#79c0ff",
            "C++": "#58a6ff",
            "Otros": "#8b949e",
        },
        "lang_fallback": ["#58a6ff", "#d2a8ff", "#3fb950", "#e3b341", "#ffa657"],
    },
    "light": {
        "bg": "#ffffff",
        "surface": "#f6f8fa",
        "border": "#d0d7de",
        "divider": "#eaeef2",
        "text": "#1f2328",
        "muted": "#57606a",
        "green": "#1a7f37",
        "blue": "#0969da",
        "light_blue": "#0550ae",
        "purple": "#8250df",
        "yellow": "#9a6700",
        "orange": "#bc4c00",
        "heatmap": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
        "heatmap_empty_stroke": "#d0d7de",
        "lang_colors": {
            "C#": "#7346E6",
            "JavaScript": "#9a6700",
            "TypeScript": "#0969da",
            "HTML": "#bc4c00",
            "CSS": "#0550ae",
            "Python": "#1a7f37",
            "SQL": "#0550ae",
            "TSQL": "#0550ae",
            "PLpgSQL": "#0550ae",
            "Shell": "#1a7f37",
            "Java": "#bc4c00",
            "C": "#0550ae",
            "C++": "#0969da",
            "Otros": "#57606a",
        },
        "lang_fallback": ["#0969da", "#8250df", "#1a7f37", "#9a6700", "#bc4c00"],
    },
}

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
    allRepos: repositories(ownerAffiliations: OWNER) {
      totalCount
    }
    ownRepos: repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      totalCount
      nodes {
        name
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
""".strip()

LEVEL_MAP = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}


def http_json(
    url: str,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
) -> Any:
    """Perform a JSON HTTP request against GitHub APIs."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "developer-github-profile-stats",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_empty_weeks(num_weeks: int = 26, end_date: dt.date | None = None) -> list[list[dict[str, Any]]]:
    """Build an empty GitHub-style Sun-Sat grid for the last `num_weeks` weeks."""
    today = end_date or dt.date.today()
    days_since_sunday = (today.weekday() + 1) % 7
    current_sunday = today - dt.timedelta(days=days_since_sunday)
    start_sunday = current_sunday - dt.timedelta(weeks=num_weeks - 1)

    weeks: list[list[dict[str, Any]]] = []
    for w in range(num_weeks):
        week_days: list[dict[str, Any]] = []
        for d in range(7):
            day = start_sunday + dt.timedelta(weeks=w, days=d)
            if day <= today:
                week_days.append({"date": day.isoformat(), "count": 0, "level": 0})
        weeks.append(week_days)
    return weeks


def compute_level(count: int, max_count: int) -> int:
    """Map a daily commit count to GitHub's 0-4 heatmap intensity levels."""
    if count <= 0:
        return 0
    if max_count <= 1:
        return 2
    ratio = count / max_count
    if ratio <= 0.25:
        return 1
    if ratio <= 0.50:
        return 2
    if ratio <= 0.75:
        return 3
    return 4


def compute_activity_metrics(days: list[dict[str, Any]]) -> tuple[int, int, str | None]:
    """Compute (current_streak, best_streak, last_active_date) from sorted daily counts."""
    ordered = sorted(
        (d for d in days if d.get("date")),
        key=lambda item: str(item["date"]),
    )
    if not ordered:
        return 0, 0, None

    best_streak = 0
    run = 0
    last_active: str | None = None
    for day in ordered:
        count = int(day.get("count", 0))
        if count > 0:
            run += 1
            best_streak = max(best_streak, run)
            last_active = str(day["date"])
        else:
            run = 0

    idx = len(ordered) - 1
    if int(ordered[idx].get("count", 0)) == 0 and idx > 0:
        idx -= 1

    current_streak = 0
    while idx >= 0 and int(ordered[idx].get("count", 0)) > 0:
        current_streak += 1
        idx -= 1

    return current_streak, best_streak, last_active


def fetch_via_graphql(username: str, token: str) -> dict[str, Any]:
    """Fetch complete 12-month commit stats, heatmap, and languages via GraphQL."""
    resp = http_json(
        "https://api.github.com/graphql",
        token=token,
        payload={"query": GRAPHQL_QUERY, "variables": {"login": username}},
    )
    if resp.get("errors"):
        raise RuntimeError(f"GraphQL errors: {resp['errors']}")

    user = resp["data"]["user"]
    if not user:
        raise RuntimeError(f"GitHub user '{username}' not found")

    contrib = user["contributionsCollection"]
    commits_12m = int(contrib["totalCommitContributions"]) + int(
        contrib.get("restrictedContributionsCount") or 0
    )

    calendar_weeks = contrib["contributionCalendar"]["weeks"]
    all_days = [
        {
            "date": day["date"],
            "count": int(day["contributionCount"]),
            "level": LEVEL_MAP.get(day["contributionLevel"], 0),
        }
        for week in calendar_weeks
        for day in week["contributionDays"]
    ]
    active_days = sum(1 for day in all_days if day["count"] > 0)
    current_streak, best_streak, last_active = compute_activity_metrics(all_days)

    recent_weeks_raw = calendar_weeks[-26:] if len(calendar_weeks) >= 26 else calendar_weeks
    weeks: list[list[dict[str, Any]]] = []
    for week in recent_weeks_raw:
        weeks.append(
            [
                {
                    "date": day["date"],
                    "count": int(day["contributionCount"]),
                    "level": LEVEL_MAP.get(day["contributionLevel"], 0),
                }
                for day in week["contributionDays"]
            ]
        )

    lang_bytes: dict[str, int] = {}
    for repo in user["ownRepos"]["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge["size"])

    return {
        "username": username,
        "commits_12m": commits_12m,
        "active_days": active_days,
        "repos_count": int(user["allRepos"]["totalCount"]),
        "current_streak": current_streak,
        "best_streak": best_streak,
        "last_active": last_active,
        "languages": normalize_languages(lang_bytes),
        "weeks": weeks,
        "updated_at": dt.date.today().isoformat(),
    }


def fetch_via_rest(username: str, token: str | None = None) -> dict[str, Any]:
    """Fallback fetcher using GitHub REST API when GraphQL token is unavailable."""
    user = http_json(f"https://api.github.com/users/{username}", token=token)
    repos = http_json(
        f"https://api.github.com/users/{username}/repos?per_page=100&type=owner&sort=updated",
        token=token,
    )

    lang_bytes: dict[str, int] = {}
    day_counts: dict[str, int] = {}
    since_dt = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=365)
    since_iso = since_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    commits_12m = 0

    for repo in repos:
        if repo.get("fork"):
            continue
        full_name = repo["full_name"]

        langs = http_json(f"https://api.github.com/repos/{full_name}/languages", token=token)
        for name, size in langs.items():
            lang_bytes[name] = lang_bytes.get(name, 0) + int(size)

        try:
            commits = http_json(
                f"https://api.github.com/repos/{full_name}/commits?author={username}&since={since_iso}&per_page=100",
                token=token,
            )
            for commit in commits:
                commits_12m += 1
                date_str = (
                    commit.get("commit", {})
                    .get("author", {})
                    .get("date", "")[:10]
                )
                if date_str:
                    day_counts[date_str] = day_counts.get(date_str, 0) + 1
        except urllib.error.HTTPError as exc:
            if exc.code != 409:  # 409 = empty repository
                raise

    weeks = build_empty_weeks(26)
    max_count = max(day_counts.values(), default=0)
    for week in weeks:
        for cell in week:
            count = day_counts.get(cell["date"], 0)
            cell["count"] = count
            cell["level"] = compute_level(count, max_count)

    all_days = [
        {"date": (dt.date.today() - dt.timedelta(days=offset)).isoformat(), "count": 0}
        for offset in range(364, -1, -1)
    ]
    for day in all_days:
        day["count"] = day_counts.get(day["date"], 0)
    current_streak, best_streak, last_active = compute_activity_metrics(all_days)

    return {
        "username": username,
        "commits_12m": commits_12m,
        "active_days": sum(1 for c in day_counts.values() if c > 0),
        "repos_count": int(user.get("public_repos", len(repos))),
        "current_streak": current_streak,
        "best_streak": best_streak,
        "last_active": last_active,
        "languages": normalize_languages(lang_bytes),
        "weeks": weeks,
        "updated_at": dt.date.today().isoformat(),
    }


def normalize_languages(lang_bytes: dict[str, int], max_items: int = 5) -> list[dict[str, Any]]:
    """Return top languages with percentages summing to 100.0%."""
    total = sum(v for v in lang_bytes.values() if v > 0)
    if total <= 0:
        return []

    sorted_langs = sorted(
        ((k, v) for k, v in lang_bytes.items() if v > 0),
        key=lambda item: item[1],
        reverse=True,
    )

    if len(sorted_langs) > max_items:
        top = sorted_langs[: max_items - 1]
        other_bytes = sum(v for _, v in sorted_langs[max_items - 1 :])
        top.append(("Otros", other_bytes))
    else:
        top = sorted_langs

    result: list[dict[str, Any]] = []
    running_pct = 0.0
    for idx, (name, size) in enumerate(top):
        if idx == len(top) - 1:
            pct = round(max(0.0, 100.0 - running_pct), 1)
        else:
            pct = round((size / total) * 100.0, 1)
            running_pct += pct
        result.append({"name": name, "bytes": size, "pct": pct})

    return result


def get_lang_color(name: str, idx: int, palette: dict[str, Any]) -> str:
    """Resolve theme-appropriate color for a programming language."""
    if name in palette["lang_colors"]:
        return palette["lang_colors"][name]
    fallback = palette["lang_fallback"]
    return fallback[idx % len(fallback)]


def format_number(value: int) -> str:
    """Format integer counters with a dot separator for readability."""
    return f"{value:,}".replace(",", ".")


def truncate_label(text: str, max_len: int = 14) -> str:
    """Truncate long language names so they never collide with the bar."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def render_svg(stats: dict[str, Any], theme_name: str) -> str:
    """Render a dark or light terminal-style SVG card from stats data."""
    p = THEMES[theme_name]
    username = html.escape(stats["username"])
    updated_at = html.escape(stats.get("updated_at", dt.date.today().isoformat()))
    languages: list[dict[str, Any]] = stats.get("languages", [])
    weeks: list[list[dict[str, Any]]] = stats.get("weeks") or build_empty_weeks(26)

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" font-family="{FONT_FAMILY}" '
        f'role="img" aria-label="erik@unaj:~/stats">',
        f'  <rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{HEIGHT - 1}" rx="10" '
        f'fill="{p["bg"]}" stroke="{p["border"]}" stroke-width="1"/>',
        '  <path d="M 1 10.5 A 9.5 9.5 0 0 1 10.5 1 L 869.5 1 A 9.5 9.5 0 0 1 879 10.5 '
        f'L 879 32 L 1 32 Z" fill="{p["surface"]}"/>',
        f'  <line x1="1" y1="32" x2="{WIDTH - 1}" y2="32" stroke="{p["border"]}" stroke-width="1"/>',
        '  <circle cx="18" cy="16.5" r="5" fill="#ff5f56"/>',
        '  <circle cx="35" cy="16.5" r="5" fill="#ffbd2e"/>',
        '  <circle cx="52" cy="16.5" r="5" fill="#27c93f"/>',
        f'  <text x="440.0" y="20.5" text-anchor="middle" font-size="11.5" fill="{p["muted"]}">erik@unaj:~/stats</text>',
        "",
        f'  <text x="28" y="60" font-size="13" fill="{p["green"]}">$</text>',
        f'  <text x="42" y="60" font-size="13" fill="{p["blue"]}">gh</text>',
        f'  <text x="64" y="60" font-size="13" fill="{p["text"]}">stats --user {username}</text>',
        f'  <text x="852" y="60" text-anchor="end" font-size="11" fill="{p["muted"]}">actualizado · {updated_at}</text>',
        "",
        f'  <line x1="28" y1="76" x2="852" y2="76" stroke="{p["divider"]}" stroke-width="1"/>',
        f'  <line x1="440" y1="90" x2="440" y2="286" stroke="{p["divider"]}" stroke-width="1"/>',
        "",
        f'  <text x="28" y="100" font-size="12" font-weight="600" fill="{p["muted"]}">lenguajes más usados</text>',
    ]

    # Left column: stacked bar + per-language rows
    bar_x = 28.0
    bar_y = 112.0
    bar_w = 388.0
    bar_h = 10.0

    if languages:
        lines.append("  <defs>")
        lines.append(
            f'    <clipPath id="lang-bar-clip-{theme_name}">'
            f'<rect x="{bar_x:.0f}" y="{bar_y:.0f}" width="{bar_w:.0f}" height="{bar_h:.0f}" rx="5"/>'
            "</clipPath>"
        )
        lines.append("  </defs>")
        lines.append(
            f'  <rect x="{bar_x:.0f}" y="{bar_y:.0f}" width="{bar_w:.0f}" height="{bar_h:.0f}" '
            f'rx="5" fill="{p["surface"]}"/>'
        )
        lines.append(f'  <g clip-path="url(#lang-bar-clip-{theme_name})">')

        cursor_x = bar_x
        total_pct = sum(item["pct"] for item in languages) or 100.0
        for idx, item in enumerate(languages):
            color = get_lang_color(item["name"], idx, p)
            if idx == len(languages) - 1:
                seg_w = max(0.0, (bar_x + bar_w) - cursor_x)
            else:
                seg_w = round((item["pct"] / total_pct) * bar_w, 2)
            lines.append(
                f'    <rect x="{cursor_x:.2f}" y="{bar_y:.0f}" width="{seg_w:.2f}" '
                f'height="{bar_h:.0f}" fill="{color}"/>'
            )
            cursor_x += seg_w
        lines.append("  </g>")

        row_start_y = 148
        row_step = 28
        track_x = 180
        track_w = 170
        for idx, item in enumerate(languages):
            row_y = row_start_y + idx * row_step
            color = get_lang_color(item["name"], idx, p)
            label = html.escape(truncate_label(item["name"]))
            pct = float(item["pct"])
            fill_w = max(4.0, round((pct / 100.0) * track_w, 1))
            lines.append(
                f'  <circle cx="33" cy="{row_y - 4}" r="4.5" fill="{color}"/>'
            )
            lines.append(
                f'  <text x="47" y="{row_y}" font-size="12.5" font-weight="600" fill="{p["text"]}">{label}</text>'
            )
            lines.append(
                f'  <rect x="{track_x}" y="{row_y - 7}" width="{track_w}" height="6" rx="3" fill="{p["surface"]}"/>'
            )
            lines.append(
                f'  <rect x="{track_x}" y="{row_y - 7}" width="{fill_w}" height="6" rx="3" fill="{color}"/>'
            )
            lines.append(
                f'  <text x="416" y="{row_y}" text-anchor="end" font-size="12" fill="{p["muted"]}">{pct:.1f}%</text>'
            )
    else:
        lines.append(
            f'  <rect x="{bar_x:.0f}" y="{bar_y:.0f}" width="{bar_w:.0f}" height="{bar_h:.0f}" '
            f'rx="5" fill="{p["surface"]}" stroke="{p["border"]}" stroke-width="1"/>'
        )
        lines.append(
            f'  <text x="28" y="156" font-size="12.5" fill="{p["muted"]}">Sin lenguajes indexados todavía.</text>'
        )

    lines.append("")
    lines.append(f'  <text x="464" y="100" font-size="12" font-weight="600" fill="{p["muted"]}">actividad</text>')

    # Right column: 3 summary metric boxes
    repos_count = int(stats.get("repos_count", stats.get("public_repos", 0)))
    cards = [
        (464, format_number(int(stats.get("commits_12m", 0))), "commits (12m)", p["green"]),
        (597, format_number(int(stats.get("active_days", 0))), "días activos", p["blue"]),
        (730, format_number(repos_count), "repositorios", p["purple"]),
    ]
    for card_x, value, label, accent in cards:
        center_x = card_x + 61.0
        lines.append(
            f'  <rect x="{card_x}" y="112" width="122" height="50" rx="6" '
            f'fill="{p["surface"]}" stroke="{p["border"]}" stroke-width="1"/>'
        )
        lines.append(
            f'  <text x="{center_x:.1f}" y="136" text-anchor="middle" font-size="18" '
            f'font-weight="700" fill="{accent}">{html.escape(value)}</text>'
        )
        lines.append(
            f'  <text x="{center_x:.1f}" y="153" text-anchor="middle" font-size="10.5" '
            f'fill="{p["muted"]}">{html.escape(label)}</text>'
        )

    # Heatmap header & legend
    lines.append("")
    lines.append(f'  <text x="464" y="182" font-size="11" fill="{p["muted"]}">últimas 26 semanas</text>')
    lines.append(f'  <text x="758" y="182" text-anchor="end" font-size="10" fill="{p["muted"]}">menos</text>')
    for lvl in range(5):
        lx = 764 + lvl * 12
        fill_color = p["heatmap"][lvl]
        stroke_attr = (
            f' stroke="{p["heatmap_empty_stroke"]}" stroke-width="0.8"' if lvl == 0 else ""
        )
        lines.append(
            f'  <rect x="{lx}" y="174" width="9" height="9" rx="2" fill="{fill_color}"{stroke_attr}/>'
        )
    lines.append(f'  <text x="826" y="182" font-size="10" fill="{p["muted"]}">más</text>')

    # 26-week contribution heatmap grid
    grid_x = 491
    grid_y = 192
    cell_size = 11
    pitch = 14

    day_labels = [(1, "L"), (3, "X"), (5, "V")]
    for row_idx, label in day_labels:
        ly = grid_y + row_idx * pitch + 9
        lines.append(f'  <text x="464" y="{ly}" font-size="10" fill="{p["muted"]}">{label}</text>')

    for w_idx, week in enumerate(weeks[-26:]):
        cx = grid_x + w_idx * pitch
        for d_idx, cell in enumerate(week[:7]):
            cy = grid_y + d_idx * pitch
            lvl = max(0, min(4, int(cell.get("level", 0))))
            fill_color = p["heatmap"][lvl]
            stroke_attr = (
                f' stroke="{p["heatmap_empty_stroke"]}" stroke-width="0.8"' if lvl == 0 else ""
            )
            date_str = html.escape(str(cell.get("date", "")))
            count = int(cell.get("count", 0))
            noun = "contribución" if count == 1 else "contribuciones"
            title_txt = f"{date_str}: {count} {noun}" if date_str else f"{count} {noun}"
            lines.append(
                f'  <rect x="{cx}" y="{cy}" width="{cell_size}" height="{cell_size}" '
                f'rx="2" fill="{fill_color}"{stroke_attr}><title>{title_txt}</title></rect>'
            )

    # Bottom status strip: streaks and latest contribution
    flat_days = [cell for week in weeks[-26:] for cell in week]
    fallback_cur, fallback_best, fallback_last = compute_activity_metrics(flat_days)
    current_streak = int(stats.get("current_streak", fallback_cur))
    best_streak = int(stats.get("best_streak", fallback_best))
    last_active = stats.get("last_active") or fallback_last or "—"

    cur_unit = "día" if current_streak == 1 else "días"
    best_unit = "día" if best_streak == 1 else "días"

    lines.append("")
    lines.append(f'  <line x1="28" y1="298" x2="852" y2="298" stroke="{p["divider"]}" stroke-width="1"/>')
    lines.append(
        f'  <text x="28" y="319" font-size="11.5" fill="{p["muted"]}">'
        f'racha actual: <tspan font-weight="600" fill="{p["green"]}">{current_streak} {cur_unit}</tspan>'
        f'  ·  mejor racha: <tspan font-weight="600" fill="{p["blue"]}">{best_streak} {best_unit}</tspan>'
        f'  ·  último aporte: <tspan font-weight="600" fill="{p["text"]}">{html.escape(str(last_active))}</tspan>'
        "</text>"
    )

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate GitHub profile stats SVGs.")
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_USER", "erikescalante"),
        help="GitHub username to inspect",
    )
    parser.add_argument(
        "--output-dir",
        default="assets",
        help="Directory where stats-dark.svg and stats-light.svg are written",
    )
    parser.add_argument(
        "--input-json",
        default=None,
        help="Optional precomputed JSON stats file (skips API requests)",
    )
    parser.add_argument(
        "--offline-placeholder",
        action="store_true",
        help="Generate empty/initial SVGs if API requests are unavailable",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    token = (
        os.environ.get("STATS_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
    )

    if args.input_json:
        with open(args.input_json, "r", encoding="utf-8") as fh:
            stats = json.load(fh)
    else:
        try:
            if token:
                stats = fetch_via_graphql(args.username, token)
            else:
                stats = fetch_via_rest(args.username)
        except Exception as exc:
            if not args.offline_placeholder:
                print(f"Error fetching GitHub stats: {exc}", file=sys.stderr)
                return 1
            stats = {
                "username": args.username,
                "commits_12m": 0,
                "active_days": 0,
                "repos_count": 0,
                "languages": [],
                "weeks": build_empty_weeks(26),
                "updated_at": dt.date.today().isoformat(),
            }

    os.makedirs(args.output_dir, exist_ok=True)
    for theme in ("dark", "light"):
        out_path = os.path.join(args.output_dir, f"stats-{theme}.svg")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(render_svg(stats, theme))
        print(f"Wrote {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

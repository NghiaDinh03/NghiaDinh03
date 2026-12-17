import argparse
import datetime
import json
import os
import re
import urllib.error
import urllib.request


LANG_COLORS = {
    "Python": "#3572A5",
    "TypeScript": "#3178C6",
    "JavaScript": "#F1E05A",
    "Vue": "#41B883",
    "Go": "#00ADD8",
    "PHP": "#4F5D95",
    "C++": "#F34B7D",
    "C": "#555555",
    "HTML": "#E34C26",
    "CSS": "#563D7C",
    "Shell": "#89E051",
    "Dockerfile": "#384D54",
    "PowerShell": "#012456",
}


def http_get(url, token=None, accept="application/vnd.github+json"):
    headers = {
        "User-Agent": "NghiaDinh03-Profile-Metrics",
        "Accept": accept,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_contributions(username, token=None):
    html = http_get(
        f"https://github.com/users/{username}/contributions",
        token=None,
        accept="text/html",
    )

    total_match = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", html, re.IGNORECASE)
    yearly_total = int(total_match.group(1).replace(",", "")) if total_match else 0

    id_to_date = {}
    id_to_level = {}
    for td in re.finditer(r"<td\b[^>]*>", html):
        tag = td.group(0)
        d_m = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
        id_m = re.search(r'id="([^"]+)"', tag)
        lv_m = re.search(r'data-level="(\d+)"', tag)
        if d_m and id_m:
            cid = id_m.group(1)
            id_to_date[cid] = d_m.group(1)
            id_to_level[cid] = int(lv_m.group(1)) if lv_m else 0

    id_to_count = {}
    for tip in re.finditer(r'<tool-tip\b[^>]*for="([^"]+)"[^>]*>(.*?)</tool-tip>', html, re.DOTALL):
        cid = tip.group(1)
        text = re.sub(r"<[^>]+>", "", tip.group(2)).strip()
        num_m = re.match(r"([\d,]+)\s+contribution", text, re.IGNORECASE)
        if num_m:
            id_to_count[cid] = int(num_m.group(1).replace(",", ""))
        elif text.lower().startswith("no contribution"):
            id_to_count[cid] = 0

    daily = {}
    level_fallback = {0: 0, 1: 1, 2: 3, 3: 6, 4: 10}
    for cid, d_str in id_to_date.items():
        if cid in id_to_count:
            daily[d_str] = id_to_count[cid]
        else:
            daily[d_str] = level_fallback.get(id_to_level.get(cid, 0), 0)

    sorted_days = sorted(daily.items(), key=lambda x: x[0])
    if not yearly_total and sorted_days:
        yearly_total = sum(v for _, v in sorted_days)

    return yearly_total, sorted_days


def fetch_repo_telemetry(username, token=None):
    user_data = json.loads(http_get(f"https://api.github.com/users/{username}", token=token))
    followers = user_data.get("followers", 0)
    public_repos_count = user_data.get("public_repos", 0)

    repos = []
    page = 1
    while page <= 3:
        chunk = json.loads(
            http_get(
                f"https://api.github.com/users/{username}/repos?per_page=100&page={page}&sort=updated",
                token=token,
            )
        )
        if not chunk:
            break
        repos.extend(chunk)
        if len(chunk) < 100:
            break
        page += 1

    own_repos = [r for r in repos if not r.get("fork")]
    total_stars = sum(r.get("stargazers_count", 0) for r in repos)

    lang_weights = {}
    for r in own_repos:
        if token and r.get("languages_url"):
            try:
                ldata = json.loads(http_get(r["languages_url"], token=token))
                for k, b in ldata.items():
                    if k not in ("Jupyter Notebook",):
                        lang_weights[k] = lang_weights.get(k, 0) + max(int(b), 1)
                continue
            except Exception:
                pass
        primary = r.get("language")
        if primary:
            size_kb = max(int(r.get("size", 100)), 50)
            lang_weights[primary] = lang_weights.get(primary, 0) + size_kb * 1024

    if not lang_weights:
        lang_weights = {"Python": 45, "TypeScript": 25, "JavaScript": 15, "Vue": 10, "Shell": 5}

    sorted_langs = sorted(lang_weights.items(), key=lambda x: x[1], reverse=True)[:6]
    total_w = sum(v for _, v in sorted_langs) or 1
    lang_pcts = [
        {
            "name": name,
            "pct": round(val * 100.0 / total_w, 1),
            "color": LANG_COLORS.get(name, "#38BDF8"),
        }
        for name, val in sorted_langs
    ]

    return {
        "followers": followers,
        "public_repos": public_repos_count,
        "own_public_repos": len(own_repos),
        "total_stars": total_stars,
        "languages": lang_pcts,
    }


def compute_streaks(sorted_days):
    active_days = sum(1 for _, c in sorted_days if c > 0)
    longest = 0
    cur = 0
    for _, c in sorted_days:
        if c > 0:
            cur += 1
            if cur > longest:
                longest = cur
        else:
            cur = 0
    last_31 = sorted_days[-31:] if len(sorted_days) >= 31 else sorted_days
    last_31_sum = sum(c for _, c in last_31)
    peak_31 = max((c for _, c in last_31), default=0)
    return active_days, longest, last_31, last_31_sum, peak_31


def smooth_svg_path(points):
    if not points:
        return ""
    if len(points) == 1:
        return f"M {points[0][0]:.1f},{points[0][1]:.1f}"
    d = [f"M {points[0][0]:.1f},{points[0][1]:.1f}"]
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else p2
        cp1x = p1[0] + (p2[0] - p0[0]) / 6.0
        cp1y = p1[1] + (p2[1] - p0[1]) / 6.0
        cp2x = p2[0] - (p3[0] - p1[0]) / 6.0
        cp2y = p2[1] - (p3[1] - p1[1]) / 6.0
        baseline = max(pt[1] for pt in points)
        cp1y = min(cp1y, baseline)
        cp2y = min(cp2y, baseline)
        d.append(f"C {cp1x:.1f},{cp1y:.1f} {cp2x:.1f},{cp2y:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    return " ".join(d)


def render_telemetry_bento(yearly_total, active_days, longest_streak, last_31_sum, repo_meta, updated_str):
    langs = repo_meta["languages"]
    bar_x = 468
    bar_w = 356
    bar_segments = []
    cursor = float(bar_x)
    for idx, item in enumerate(langs):
        seg_w = (item["pct"] / 100.0) * bar_w
        if idx == len(langs) - 1:
            seg_w = max(0.0, (bar_x + bar_w) - cursor)
        if seg_w > 0.5:
            bar_segments.append(
                f'<rect x="{cursor:.1f}" y="72" width="{seg_w:.1f}" height="10" fill="{item["color"]}"/>'
            )
            cursor += seg_w

    legend_items = []
    for idx, item in enumerate(langs):
        col = idx % 2
        row = idx // 2
        lx = 468 + col * 182
        ly = 112 + row * 28
        legend_items.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{item["color"]}"/>'
            f'<text x="{lx + 16}" y="{ly}" fill="#E2E8F0" font-size="12.5" font-weight="600">{item["name"]}</text>'
            f'<text x="{lx + 164}" y="{ly}" text-anchor="end" fill="#94A3B8" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="12">{item["pct"]:.1f}%</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="860" height="214" viewBox="0 0 860 214" fill="none">
  <defs>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="72" width="{bar_w}" height="10" rx="5"/>
    </clipPath>
  </defs>

  <g font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,Roboto,sans-serif">
    <!-- Left Card: Contribution & Engineering Telemetry -->
    <rect x="1" y="1" width="420" height="212" rx="14" fill="#0D1117" stroke="#1E293B" stroke-width="1.5"/>
    <text x="26" y="34" fill="#38BDF8" font-size="11.5" font-weight="700" letter-spacing="1">CONTRIBUTION &amp; IMPACT TELEMETRY</text>
    <text x="396" y="34" text-anchor="end" fill="#64748B" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="10.5">LIVE · {updated_str}</text>

    <!-- 2x2 Stat Grid -->
    <rect x="24" y="52" width="178" height="64" rx="10" fill="#111827" stroke="#1E293B" stroke-width="1"/>
    <text x="38" y="73" fill="#94A3B8" font-size="11.5">Yearly Contributions</text>
    <text x="38" y="102" fill="#F8FAFC" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="23" font-weight="800">{yearly_total:,}</text>

    <rect x="218" y="52" width="178" height="64" rx="10" fill="#111827" stroke="#1E293B" stroke-width="1"/>
    <text x="232" y="73" fill="#94A3B8" font-size="11.5">Last 31 Days Output</text>
    <text x="232" y="102" fill="#38BDF8" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="23" font-weight="800">{last_31_sum:,}</text>

    <rect x="24" y="128" width="178" height="64" rx="10" fill="#111827" stroke="#1E293B" stroke-width="1"/>
    <text x="38" y="149" fill="#94A3B8" font-size="11.5">Active Days / Streak</text>
    <text x="38" y="178" fill="#10B981" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="20" font-weight="800">{active_days}d <tspan fill="#64748B" font-size="13">/ {longest_streak}d max</tspan></text>

    <rect x="218" y="128" width="178" height="64" rx="10" fill="#111827" stroke="#1E293B" stroke-width="1"/>
    <text x="232" y="149" fill="#94A3B8" font-size="11.5">Source Repos / Stars</text>
    <text x="232" y="178" fill="#F8FAFC" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="20" font-weight="800">{repo_meta["own_public_repos"]}+ <tspan fill="#F59E0B" font-size="14">★ {repo_meta["total_stars"]}</tspan></text>

    <!-- Right Card: Primary Engineering Languages -->
    <rect x="439" y="1" width="420" height="212" rx="14" fill="#0D1117" stroke="#1E293B" stroke-width="1.5"/>
    <text x="468" y="34" fill="#38BDF8" font-size="11.5" font-weight="700" letter-spacing="1">CORE ENGINEERING STACK (SOURCE REPOS)</text>
    <text x="824" y="57" text-anchor="end" fill="#64748B" font-size="11">Filtered: non-fork repositories</text>

    <rect x="{bar_x}" y="72" width="{bar_w}" height="10" rx="5" fill="#1E293B"/>
    <g clip-path="url(#langBarClip)">
      {"".join(bar_segments)}
    </g>

    {"".join(legend_items)}
  </g>
</svg>
"""


def render_activity_graph(last_31, yearly_total, peak_31, updated_str):
    if not last_31:
        today = datetime.date.today()
        last_31 = [((today - datetime.timedelta(days=30 - i)).isoformat(), 0) for i in range(31)]

    chart_x0 = 56.0
    chart_x1 = 824.0
    chart_y0 = 68.0
    chart_y1 = 224.0
    chart_w = chart_x1 - chart_x0
    chart_h = chart_y1 - chart_y0

    max_val = max(max(c for _, c in last_31), 4)
    y_top = int(((max_val + 3) // 4) * 4)

    grid_lines = []
    for step in range(5):
        val = int(round(y_top * step / 4.0))
        y = chart_y1 - (step / 4.0) * chart_h
        grid_lines.append(
            f'<line x1="{chart_x0}" y1="{y:.1f}" x2="{chart_x1}" y2="{y:.1f}" stroke="#1E293B" stroke-width="1" stroke-dasharray="3 4"/>'
            f'<text x="{chart_x0 - 12}" y="{y + 4:.1f}" text-anchor="end" fill="#64748B" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="10.5">{val}</text>'
        )

    n = len(last_31)
    pts = []
    for idx, (_, count) in enumerate(last_31):
        px = chart_x0 + (idx / max(n - 1, 1)) * chart_w
        py = chart_y1 - (count / float(y_top)) * chart_h
        pts.append((px, py))

    line_path = smooth_svg_path(pts)
    area_path = f"{line_path} L {pts[-1][0]:.1f},{chart_y1:.1f} L {pts[0][0]:.1f},{chart_y1:.1f} Z"

    x_labels = []
    for idx, (d_str, _) in enumerate(last_31):
        if idx % 3 == 0 or idx == n - 1:
            px = pts[idx][0]
            short_d = d_str[5:]
            x_labels.append(
                f'<text x="{px:.1f}" y="{chart_y1 + 22:.1f}" text-anchor="middle" fill="#64748B" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="10">{short_d}</text>'
            )

    nodes = []
    for idx, ((d_str, count), (px, py)) in enumerate(zip(last_31, pts)):
        if count > 0:
            nodes.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5.5" fill="#0EA5E9" fill-opacity="0.22"/>'
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="#38BDF8" stroke="#0D1117" stroke-width="1.2"/>'
            )
            if count >= max(3, int(y_top * 0.45)):
                nodes.append(
                    f'<text x="{px:.1f}" y="{max(py - 9, 58):.1f}" text-anchor="middle" fill="#7DD3FC" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="10" font-weight="700">{count}</text>'
                )
        else:
            nodes.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2" fill="#1E293B"/>'
            )

    start_label = last_31[0][0]
    end_label = last_31[-1][0]

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="860" height="272" viewBox="0 0 860 272" fill="none">
  <defs>
    <linearGradient id="areaFill" x1="0" y1="{chart_y0}" x2="0" y2="{chart_y1}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.34"/>
      <stop offset="75%" stop-color="#0284C7" stop-opacity="0.07"/>
      <stop offset="100%" stop-color="#0D1117" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="strokeGrad" x1="{chart_x0}" y1="0" x2="{chart_x1}" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0284C7"/>
      <stop offset="50%" stop-color="#38BDF8"/>
      <stop offset="100%" stop-color="#7DD3FC"/>
    </linearGradient>
  </defs>

  <rect x="1" y="1" width="858" height="270" rx="14" fill="#0D1117" stroke="#1E293B" stroke-width="1.5"/>

  <g font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,Roboto,sans-serif">
    <text x="28" y="32" fill="#F8FAFC" font-size="14" font-weight="700">NghiaDinh03 · 31-Day Contribution Activity Graph</text>
    <text x="28" y="49" fill="#64748B" font-size="11.5">Window: {start_label} → {end_label}  ·  Peak: {peak_31} commits/day  ·  12-Month Total: {yearly_total:,}</text>

    <rect x="646" y="18" width="186" height="24" rx="12" fill="#0F172A" stroke="#1E3A5F" stroke-width="1"/>
    <circle cx="660" cy="30" r="3.5" fill="#10B981"/>
    <text x="671" y="34" fill="#7DD3FC" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="10" font-weight="600">GITHUB ACTIONS · {updated_str}</text>

    {"".join(grid_lines)}

    <path d="{area_path}" fill="url(#areaFill)"/>
    <path d="{line_path}" fill="none" stroke="url(#strokeGrad)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>

    {"".join(nodes)}
    {"".join(x_labels)}
  </g>
</svg>
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", default="NghiaDinh03")
    parser.add_argument("--out-dir", default="dist-metrics")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    os.makedirs(args.out_dir, exist_ok=True)

    vn_tz = datetime.timezone(datetime.timedelta(hours=7))
    updated_str = datetime.datetime.now(vn_tz).strftime("%Y-%m-%d")

    yearly_total, sorted_days = fetch_contributions(args.username, token=token)
    repo_meta = fetch_repo_telemetry(args.username, token=token)
    active_days, longest_streak, last_31, last_31_sum, peak_31 = compute_streaks(sorted_days)

    bento_svg = render_telemetry_bento(
        yearly_total=yearly_total,
        active_days=active_days,
        longest_streak=longest_streak,
        last_31_sum=last_31_sum,
        repo_meta=repo_meta,
        updated_str=updated_str,
    )
    graph_svg = render_activity_graph(
        last_31=last_31,
        yearly_total=yearly_total,
        peak_31=peak_31,
        updated_str=updated_str,
    )

    with open(os.path.join(args.out_dir, "telemetry-bento.svg"), "w", encoding="utf-8") as f:
        f.write(bento_svg)
    with open(os.path.join(args.out_dir, "activity-graph.svg"), "w", encoding="utf-8") as f:
        f.write(graph_svg)

    print(
        f"Generated SVGs for {args.username}: yearly={yearly_total}, "
        f"31d={last_31_sum}, active_days={active_days}, longest_streak={longest_streak}"
    )


if __name__ == "__main__":
    main()

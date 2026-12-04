#!/usr/bin/env python3
"""
build.py — TV Today Dashboard builder
Reads ICS calendar URLs from CAL_URLS env var, produces dist/index.html.
"""

import os
import sys
import datetime
import pathlib
import urllib.request
from zoneinfo import ZoneInfo

from icalendar import Calendar
import recurring_ical_events

TZ = ZoneInfo("America/New_York")
DIST = pathlib.Path("dist")
DIST.mkdir(exist_ok=True)

# ── Secrets ────────────────────────────────────────────────────────────────
raw_urls = os.environ.get("CAL_URLS", "")
cal_urls = [u.strip() for u in raw_urls.splitlines() if u.strip()]

raw_hide = os.environ.get("HIDE_WORDS", "")
hide_words = [w.strip().lower() for w in raw_hide.split(",") if w.strip()]

# 1-based index of the Outlook calendar in CAL_URLS (0 = disabled)
OUTLOOK_CAL_INDEX = int(os.environ.get("OUTLOOK_CAL_INDEX", "1"))

# Calendar owner labels and colors (index = 1-based position in CAL_URLS)
CAL_OWNERS = {
    1: ("Josh", "#4fc3f7"),   # blue
    2: ("Jami", "#f48fb1"),   # coral/pink
}

if not cal_urls:
    if len(sys.argv) > 1:
        cal_urls = [f"file://{sys.argv[1]}"]
    else:
        print("WARNING: CAL_URLS not set and no test file provided. Generating empty page.")

# ── Helpers ─────────────────────────────────────────────────────────────────

def fetch_cal(url: str) -> bytes:
    if url.startswith("file://"):
        with open(url[7:], "rb") as f:
            return f.read()
    req = urllib.request.Request(url, headers={"User-Agent": "tv-today-build/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def to_local_dt(val) -> datetime.datetime:
    if isinstance(val, datetime.datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=TZ)
        return val.astimezone(TZ)
    return datetime.datetime(val.year, val.month, val.day, tzinfo=TZ)


def is_all_day(val) -> bool:
    return not isinstance(val, datetime.datetime)


def sanitize_title(title: str) -> str:
    low = title.lower()
    for w in hide_words:
        if w in low:
            return "Busy"
    return title


def fmt_time(dt: datetime.datetime) -> str:
    return dt.strftime("%-I:%M %p").lstrip("0") if sys.platform != "win32" else dt.strftime("%I:%M %p").lstrip("0")


def collect_events(start_date: datetime.date, end_date: datetime.date) -> list:
    events = []
    for cal_idx, url in enumerate(cal_urls, start=1):
        is_outlook = (cal_idx == OUTLOOK_CAL_INDEX)
        try:
            data = fetch_cal(url)
        except Exception as e:
            print(f"  WARNING: could not fetch calendar: {e}", file=sys.stderr)
            continue
        cal = Calendar.from_ical(data)
        dt_start = datetime.datetime(start_date.year, start_date.month, start_date.day, tzinfo=TZ)
        dt_end   = datetime.datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59, tzinfo=TZ)
        for comp in recurring_ical_events.of(cal).between(dt_start, dt_end):
            if comp.name != "VEVENT":
                continue
            raw_start = comp.get("DTSTART").dt
            raw_end   = comp.get("DTEND", comp.get("DTSTART")).dt
            allday = is_all_day(raw_start)
            ev_start = to_local_dt(raw_start)
            ev_end   = to_local_dt(raw_end)
            if is_outlook:
                title = "Meeting"
            else:
                title = sanitize_title(str(comp.get("SUMMARY", "No title")))
            owner, color = CAL_OWNERS.get(cal_idx, ("", "#f0f0f0"))
            events.append({
                "start":  ev_start,
                "end":    ev_end,
                "title":  title,
                "allday": allday,
                "owner":  owner,
                "color":  color,
            })
    events.sort(key=lambda e: (e["start"], e["allday"]))
    return events


def group_by_date(events: list, dates: list) -> dict:
    grouped = {d: [] for d in dates}
    for ev in events:
        d = ev["start"].date()
        if d in grouped:
            grouped[d].append(ev)
    return grouped


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ── HTML helpers ─────────────────────────────────────────────────────────────

def event_html(ev: dict) -> str:
    if ev["allday"]:
        time_str = "All day"
    else:
        time_str = f"{fmt_time(ev['start'])} – {fmt_time(ev['end'])}"
    title = esc(ev["title"])
    color = ev.get("color", "#f0f0f0")
    owner = ev.get("owner", "")
    owner_html = f'<span class="ev-owner" style="color:{color}">{owner}</span>' if owner else ""
    return f"""
      <li class="event">
        <span class="ev-time">{time_str}</span>
        <span class="ev-title" style="color:{color}">{title}</span>
        {owner_html}
      </li>"""


def day_section_html(label: str, events: list, is_today: bool) -> str:
    cls = "day-section today" if is_today else "day-section upcoming"
    if events:
        items = "".join(event_html(e) for e in events)
        body = f"<ul class='event-list'>{items}</ul>"
    else:
        body = "<p class='no-events'>No events</p>"
    return f"""
  <section class="{cls}">
    <h2 class="day-label">{label}</h2>
    {body}
  </section>"""


def mini_day_html(d: datetime.date, events: list, is_today: bool) -> str:
    if sys.platform != "win32":
        label = d.strftime("%-m/%-d %a") if not is_today else "Today"
    else:
        label = d.strftime("%m/%d %a").lstrip("0") if not is_today else "Today"

    if not events:
        dots = '<span class="mini-none">—</span>'
    else:
        parts = []
        for ev in events[:4]:  # cap at 4 per day to avoid overflow
            color = ev.get("color", "#f0f0f0")
            t = esc(ev["title"])
            if ev["allday"]:
                time_part = ""
            else:
                time_part = f'<span class="mini-time">{fmt_time(ev["start"])}</span> '
            parts.append(f'<li style="color:{color}">{time_part}{t}</li>')
        extra = len(events) - 4
        if extra > 0:
            parts.append(f'<li class="mini-more">+{extra} more</li>')
        dots = f'<ul class="mini-list">{"".join(parts)}</ul>'

    cls = "mini-day today" if is_today else "mini-day"
    return f'<div class="{cls}"><span class="mini-label">{label}</span>{dots}</div>'


# ── Build ─────────────────────────────────────────────────────────────────────

now_local = datetime.datetime.now(tz=TZ)
today = now_local.date()

# Left panel: today + next 3 weekdays
left_dates = []
d = today
while len(left_dates) < 4:
    if d.weekday() < 5:
        left_dates.append(d)
    d += datetime.timedelta(days=1)

# Right panel: remaining weekdays within 2 calendar weeks from today
two_weeks_out = today + datetime.timedelta(days=14)
right_dates = []
while d <= two_weeks_out:
    if d.weekday() < 5:
        right_dates.append(d)
    d += datetime.timedelta(days=1)

all_dates = left_dates + right_dates
all_events = collect_events(all_dates[0], all_dates[-1])
grouped = group_by_date(all_events, all_dates)

build_ts = now_local.strftime("%b %-d, %Y %-I:%M %p %Z") if sys.platform != "win32" \
           else now_local.strftime("%b %d, %Y %I:%M %p %Z").replace(" 0", " ")


def day_label(d: datetime.date) -> str:
    if d == today:
        return "Today"
    if d == today + datetime.timedelta(days=1):
        return "Tomorrow"
    if sys.platform != "win32":
        return d.strftime("%A, %b %-d")
    return d.strftime("%A, %b %d")


left_html = ""
for i, d in enumerate(left_dates):
    left_html += day_section_html(day_label(d), grouped[d], i == 0)

right_html = ""
for d in right_dates:
    jami_events = [e for e in grouped[d] if e.get("owner") == "Jami"]
    if jami_events:
        right_html += mini_day_html(d, jami_events, False)

today_str = today.strftime("%A, %B %-d, %Y") if sys.platform != "win32" \
            else today.strftime("%A, %B %d, %Y")

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="refresh" content="600">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Today</title>
<style>
  :root {{
    --bg: #0d0d0d;
    --surface: #1a1a1a;
    --accent: #4fc3f7;
    --text: #f0f0f0;
    --muted: #9e9e9e;
    --today-border: #4fc3f7;
    --upcoming-border: #444;
    --divider: #2a2a2a;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    background: var(--bg);
    color: var(--text);
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 28px;
    line-height: 1.4;
    height: 100vh;
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }}
  header {{
    padding: 24px 48px 14px;
    border-bottom: 2px solid #333;
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    flex-shrink: 0;
    gap: 8px;
  }}
  #date-display {{
    font-size: 2rem;
    font-weight: 700;
    color: var(--accent);
    letter-spacing: 0.01em;
  }}
  #clock {{
    font-size: 3.2rem;
    font-weight: 300;
    letter-spacing: 0.04em;
    min-width: 7ch;
    text-align: right;
  }}
  .panels {{
    display: flex;
    flex: 1;
    overflow: hidden;
  }}

  /* ── Left panel: detail view ── */
  .left-panel {{
    flex: 0 0 58%;
    padding: 20px 36px 16px 48px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    gap: 24px;
    border-right: 2px solid var(--divider);
  }}
  .day-section {{
    border-left: 6px solid var(--upcoming-border);
    padding-left: 20px;
  }}
  .day-section.today {{
    border-left-color: var(--today-border);
  }}
  .day-label {{
    font-size: 1.3rem;
    font-weight: 600;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    margin-bottom: 8px;
  }}
  .today .day-label {{
    color: var(--accent);
  }}
  .event-list {{
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }}
  .event {{
    display: flex;
    gap: 24px;
    align-items: baseline;
  }}
  .ev-time {{
    font-size: 1rem;
    color: var(--muted);
    white-space: nowrap;
    min-width: 11ch;
  }}
  .today .ev-time {{
    color: #aad4f5;
  }}
  .ev-title {{
    font-size: 1.25rem;
    font-weight: 500;
  }}
  .today .ev-title {{
    font-size: 1.5rem;
    font-weight: 600;
  }}
  .ev-owner {{
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    align-self: center;
    opacity: 0.9;
  }}
  .no-events {{
    color: var(--muted);
    font-style: italic;
    font-size: 1rem;
  }}

  /* ── Right panel: mini calendar ── */
  .right-panel {{
    flex: 1;
    padding: 20px 32px 16px 32px;
    display: flex;
    flex-direction: column;
    gap: 0;
    overflow: hidden;
  }}
  .right-heading {{
    font-size: 0.85rem;
    font-weight: 700;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.1em;
    margin-bottom: 10px;
    flex-shrink: 0;
  }}
  .mini-day {{
    display: flex;
    align-items: baseline;
    gap: 10px;
    padding: 5px 0;
    border-bottom: 1px solid #1e1e1e;
    flex-shrink: 0;
  }}
  .mini-day:last-child {{
    border-bottom: none;
  }}
  .mini-label {{
    font-size: 0.8rem;
    font-weight: 700;
    color: var(--muted);
    white-space: nowrap;
    min-width: 7ch;
    flex-shrink: 0;
  }}
  .mini-list {{
    list-style: none;
    display: flex;
    flex-wrap: wrap;
    gap: 2px 14px;
    font-size: 0.78rem;
  }}
  .mini-list li {{
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 22ch;
  }}
  .mini-time {{
    color: var(--muted);
    font-size: 0.72rem;
  }}
  .mini-none {{
    color: #444;
    font-size: 0.78rem;
  }}
  .mini-more {{
    color: var(--muted);
    font-size: 0.72rem;
  }}

  footer {{
    padding: 8px 48px 12px;
    font-size: 0.65rem;
    color: #444;
    border-top: 1px solid #1e1e1e;
    flex-shrink: 0;
  }}
</style>
</head>
<body>
<header>
  <div id="date-display">{today_str}</div>
  <div id="clock"></div>
</header>
<div class="panels">
  <div class="left-panel">
{left_html}
  </div>
  <div class="right-panel">
    <div class="right-heading">Coming up</div>
{right_html}
  </div>
</div>
<footer>Updated {build_ts}</footer>
<script>
  (function() {{
    var clock = document.getElementById('clock');
    function tick() {{
      var now = new Date();
      var h = now.getHours() % 12 || 12;
      var m = now.getMinutes().toString().padStart(2, '0');
      var ampm = now.getHours() < 12 ? 'AM' : 'PM';
      clock.textContent = h + ':' + m + ' ' + ampm;
    }}
    tick();
    setInterval(tick, 10000);
  }})();
</script>
</body>
</html>"""

out = DIST / "index.html"
out.write_text(html, encoding="utf-8")
print(f"Built {out} ({out.stat().st_size} bytes) — {len(all_events)} events across {len(all_dates)} days")

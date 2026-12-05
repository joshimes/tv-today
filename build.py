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
import json
import base64
import re
import urllib.parse
from zoneinfo import ZoneInfo

from icalendar import Calendar
import recurring_ical_events

TZ = ZoneInfo("America/New_York")
DIST = pathlib.Path("dist")
DIST.mkdir(exist_ok=True)

# ── Secrets ────────────────────────────────────────────────────────────────
raw_urls = os.environ.get("CAL_URLS", "")
cal_urls = [u.strip() for u in raw_urls.splitlines() if u.strip()]


# Calendar owner labels and colors (index = 1-based position in CAL_URLS)
CAL_OWNERS = {
    1: ("Josh", "#4fc3f7"),   # blue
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



def fmt_time(dt: datetime.datetime) -> str:
    return dt.strftime("%-I:%M %p").lstrip("0") if sys.platform != "win32" else dt.strftime("%I:%M %p").lstrip("0")


def collect_events(start_date: datetime.date, end_date: datetime.date) -> list:
    events = []
    for cal_idx, url in enumerate(cal_urls, start=1):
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
            title = "Meeting"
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


# ── Weather ───────────────────────────────────────────────────────────────────

WEATHER_LAT = 39.65
WEATHER_LON = -79.86

WMO_LABELS = {
    0: "Clear",
    1: "Mostly Clear", 2: "Partly Cloudy", 3: "Overcast",
    45: "Foggy", 48: "Icy Fog",
    51: "Light Drizzle", 53: "Drizzle", 55: "Heavy Drizzle",
    61: "Light Rain", 63: "Rain", 65: "Heavy Rain",
    71: "Light Snow", 73: "Snow", 75: "Heavy Snow", 77: "Snow Grains",
    80: "Showers", 81: "Rain Showers", 82: "Heavy Showers",
    85: "Snow Showers", 86: "Heavy Snow Showers",
    95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm",
}

WMO_ICON = {
    0: "☀️",
    1: "🌤️", 2: "⛅", 3: "☁️",
    45: "🌫️", 48: "🌫️",
    51: "🌦️", 53: "🌦️", 55: "🌧️",
    61: "🌧️", 63: "🌧️", 65: "🌧️",
    71: "🌨️", 73: "🌨️", 75: "❄️", 77: "🌨️",
    80: "🌦️", 81: "🌧️", 82: "🌧️",
    85: "🌨️", 86: "❄️",
    95: "⛈️", 96: "⛈️", 99: "⛈️",
}


def fetch_weather() -> dict | None:
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={WEATHER_LAT}&longitude={WEATHER_LON}"
        f"&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m"
        f"&hourly=temperature_2m,weather_code"
        f"&daily=temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max"
        f"&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch"
        f"&timezone=America%2FNew_York&forecast_days=4"
    )
    try:
        import json
        req = urllib.request.Request(url, headers={"User-Agent": "tv-today-build/1.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"  WARNING: weather fetch failed: {e}", file=sys.stderr)
        return None


def weather_html(data: dict | None) -> str:
    if data is None:
        return '<div class="wx-unavailable">Weather unavailable</div>'

    cur = data["current"]
    daily = data["daily"]

    temp = round(cur["temperature_2m"])
    feels = round(cur["apparent_temperature"])
    code = cur.get("weather_code", 0)
    wind = round(cur.get("wind_speed_10m", 0))
    icon = WMO_ICON.get(code, "🌡️")
    label = WMO_LABELS.get(code, "Unknown")

    # Build walk-time lookup from hourly data at 11:00
    hourly = data.get("hourly", {})
    walk_data = {}
    for ts, t, wc in zip(
        hourly.get("time", []),
        hourly.get("temperature_2m", []),
        hourly.get("weather_code", []),
    ):
        if ts.endswith("T11:00"):
            walk_data[ts[:10]] = {"temp": round(t), "code": wc}

    # Daily rows: today + next 2
    day_rows = ""
    for i in range(3):
        d = datetime.date.fromisoformat(daily["time"][i])
        if d == today:
            dlabel = "Today"
        elif d == today + datetime.timedelta(days=1):
            dlabel = "Tomorrow"
        else:
            dlabel = d.strftime("%A")
        hi = round(daily["temperature_2m_max"][i])
        lo = round(daily["temperature_2m_min"][i])
        walk = walk_data.get(daily["time"][i])
        if walk is not None:
            wicon = WMO_ICON.get(walk["code"], "")
            noon_html = f'<span class="wx-noon">{wicon} walk {walk["temp"]}°</span>'
        else:
            noon_html = ""
        dc = daily["weather_code"][i]
        pop = daily.get("precipitation_probability_max", [None]*4)[i]
        pop_html = f'<span class="wx-pop">{pop}%</span>' if pop is not None and pop >= 20 else ""
        dicon = WMO_ICON.get(dc, "🌡️")
        day_rows += f"""
    <div class="wx-day">
      <span class="wx-day-label">{dlabel}</span>
      <span class="wx-day-icon">{dicon}</span>
      <span class="wx-day-temps"><span class="wx-hi">{hi}°</span><span class="wx-lo">{lo}°</span></span>
      {pop_html}
      <span class="wx-sep">·</span>
      {noon_html}
    </div>"""

    return f"""
  <div class="wx-current">
    <div class="wx-now-label">Current Conditions</div>
    <div class="wx-icon-big">{icon}</div>
    <div class="wx-temp-big">{temp}°<span class="wx-unit">F</span></div>
    <div class="wx-desc">{label}</div>
    <div class="wx-feels">Feels like {feels}° · Wind {wind} mph</div>
  </div>
  <div class="wx-forecast">{day_rows}
  </div>"""


# ── Deliveries ───────────────────────────────────────────────────────────────

GMAIL_CLIENT_ID     = os.environ.get("GMAIL_CLIENT_ID", "")
GMAIL_CLIENT_SECRET = os.environ.get("GMAIL_CLIENT_SECRET", "")
GMAIL_REFRESH_TOKEN = os.environ.get("GMAIL_REFRESH_TOKEN", "")

# Map day names from Amazon emails to offsets from today
_DAY_NAMES = ["monday","tuesday","wednesday","thursday","friday","saturday","sunday"]

def _arriving_date(text: str) -> datetime.date | None:
    """Parse 'Arriving <Weekday>' or 'Arriving Today/Tomorrow' into a date."""
    m = re.search(r'Arriving\s+(\w+)', text, re.IGNORECASE)
    if not m:
        return None
    word = m.group(1).lower()
    if word == "today":
        return today
    if word == "tomorrow":
        return today + datetime.timedelta(days=1)
    if word in _DAY_NAMES:
        target_wd = _DAY_NAMES.index(word)
        for delta in range(1, 8):
            d = today + datetime.timedelta(days=delta)
            if d.weekday() == target_wd:
                return d
    return None


def _gmail_token() -> str:
    data = urllib.parse.urlencode({
        "client_id": GMAIL_CLIENT_ID,
        "client_secret": GMAIL_CLIENT_SECRET,
        "refresh_token": GMAIL_REFRESH_TOKEN,
        "grant_type": "refresh_token",
    }).encode()
    resp = urllib.request.urlopen(
        urllib.request.Request("https://oauth2.googleapis.com/token", data=data),
        timeout=10,
    )
    return json.loads(resp.read())["access_token"]


def _gmail_get(path: str, token: str):
    req = urllib.request.Request(
        f"https://gmail.googleapis.com/gmail/v1/users/me/{path}",
        headers={"Authorization": f"Bearer {token}"},
    )
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


def _decode_body(payload: dict) -> str:
    def _part(p):
        data = p.get("body", {}).get("data", "")
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore") if data else ""
    text = _part(payload)
    if text:
        return text
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/plain":
            t = _part(part)
            if t:
                return t
        for sub in part.get("parts", []):
            if sub.get("mimeType") == "text/plain":
                t = _part(sub)
                if t:
                    return t
    for part in payload.get("parts", []):
        if "html" in part.get("mimeType", ""):
            return _part(part)
    return ""


_CARRIER_PATTERNS = [
    ("usps",   r'\b(9[2-4]\d{20}|9[23]\d{18}|94\d{20}|92\d{20}|93\d{20}|9361\d{18}|9400\d{18}|9410\d{18}|9420\d{18}|9470\d{18}|9505\d{18})\b'),
    ("ups",    r'\b1Z[A-Z0-9]{16}\b'),
    ("fedex",  r'\b(\d{12}|\d{15}|\d{20}|96\d{20})\b'),
]

def _detect_carrier(text: str) -> tuple[str, str] | None:
    """Return (slug, tracking_number) for first carrier pattern match."""
    for slug, pattern in _CARRIER_PATTERNS:
        m = re.search(pattern, text)
        if m:
            return slug, m.group(0)
    return None


_USPS_TRACKING_URLS = {
    "usps":  "https://tools.usps.com/tracking/{number}",
    "ups":   "https://www.ups.com/track?tracknum={number}",
    "fedex": "https://www.fedex.com/fedextrack/?trknbr={number}",
}

_DELIVERED_PHRASES = ["delivered", "package delivered"]

def _playwright_status(carrier_slug: str, tracking_number: str) -> dict | None:
    """Scrape carrier tracking page with a headless browser. Returns {status_text, delivered}."""
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    except ImportError:
        return None

    url = _USPS_TRACKING_URLS.get(carrier_slug, "").format(number=tracking_number)
    if not url:
        return None

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
            page.goto(url, wait_until="networkidle", timeout=30000)

            status_text = "Tracking…"
            if carrier_slug == "usps":
                try:
                    page.wait_for_selector('[class*="tb-step"]', timeout=15000)
                    el = page.query_selector('[class*="tb-step"]')
                    if el:
                        raw = el.inner_text().strip()
                        status_text = raw.split("\n")[0].strip() or "Tracking…"
                except PWTimeout:
                    pass
            elif carrier_slug == "ups":
                try:
                    page.wait_for_selector('[data-testid="stacked-state-label"]', timeout=15000)
                    el = page.query_selector('[data-testid="stacked-state-label"]')
                    if el:
                        status_text = el.inner_text().strip() or "Tracking…"
                except PWTimeout:
                    pass
            elif carrier_slug == "fedex":
                try:
                    page.wait_for_selector('[class*="status-label"], [class*="shipment-status"]', timeout=15000)
                    el = page.query_selector('[class*="status-label"], [class*="shipment-status"]')
                    if el:
                        status_text = el.inner_text().strip() or "Tracking…"
                except PWTimeout:
                    pass

            browser.close()
            delivered = any(p in status_text.lower() for p in _DELIVERED_PHRASES)
            return {"status_text": status_text, "delivered": delivered}

    except Exception as e:
        print(f"  WARNING: Playwright tracking failed ({carrier_slug}/{tracking_number}): {e}", file=sys.stderr)
        return None


def _format_tracking_status(info: dict | None) -> str:
    if not info:
        return "Tracking…"
    return info.get("status_text", "Tracking…")


def fetch_manual_trackings() -> list:
    """Return deliveries from emails Josh sent with tracking numbers."""
    if not all([GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN]):
        return []
    try:
        token = _gmail_token()
        cutoff = int((datetime.datetime.now() - datetime.timedelta(days=14)).timestamp())
        # Search broadly — carrier detection in the body will filter to actual tracking numbers
        results = _gmail_get(f"messages?q=after:{cutoff}&maxResults=50", token)
        messages = results.get("messages", [])

        seen = set()
        trackings = []

        for msg_ref in messages:
            try:
                full = _gmail_get(f"messages/{msg_ref['id']}?format=full", token)
                headers = {h["name"]: h["value"] for h in full["payload"]["headers"]}
                subject = headers.get("Subject", "")
                body = _decode_body(full["payload"])
                text = subject + " " + body

                result = _detect_carrier(text)
                if not result:
                    continue
                carrier_slug, tracking_number = result
                if tracking_number in seen:
                    continue
                seen.add(tracking_number)

                info = _playwright_status(carrier_slug, tracking_number)
                # Skip delivered packages
                if info and info.get("delivered"):
                    continue

                carrier_label = {"usps": "USPS", "ups": "UPS", "fedex": "FedEx"}.get(carrier_slug, carrier_slug.upper())
                status_label = _format_tracking_status(info)

                trackings.append({
                    "carrier": carrier_label,
                    "number": tracking_number,
                    "status": status_label,
                    "arrive_date": None,
                    "arrive_label": None,
                })
            except Exception as e:
                print(f"  WARNING: skipping manual tracking email: {e}", file=sys.stderr)
                continue

        return trackings
    except Exception as e:
        print(f"  WARNING: manual trackings fetch failed: {e}", file=sys.stderr)
        return []


def fetch_deliveries() -> list:
    """Return list of dicts: {name, arrive_date, arrive_label} for upcoming Amazon shipments."""
    if not all([GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN]):
        return []
    try:
        token = _gmail_token()
        # Search for Amazon shipped emails in last 14 days
        cutoff = int((datetime.datetime.now() - datetime.timedelta(days=14)).timestamp())
        results = _gmail_get(f"messages?q=subject:shipped+after:{cutoff}&maxResults=20", token)
        messages = results.get("messages", [])

        seen_orders = set()
        deliveries = []

        for msg_ref in messages:
            try:
                full = _gmail_get(f"messages/{msg_ref['id']}?format=full", token)
                headers = {h["name"]: h["value"] for h in full["payload"]["headers"]}
                subject = headers.get("Subject", "")

                # Only Amazon shipped emails (direct or forwarded)
                if "shipped" not in subject.lower():
                    continue

                body = _decode_body(full["payload"])

                # Extract order number to deduplicate
                order_matches = re.findall(r'\d{3}-\d{7}-\d{7}', body)
                order_id = order_matches[0] if order_matches else msg_ref['id']
                if order_id in seen_orders:
                    continue
                seen_orders.add(order_id)

                # Parse arrival date
                arrive_date = _arriving_date(body)
                if arrive_date is None:
                    continue

                # Only show deliveries arriving within 3 days
                delta = (arrive_date - today).days
                if delta < 0 or delta > 3:
                    continue

                # Extract recipient name: "Name - CITY, ST" pattern
                name_match = re.search(r'^([A-Z][a-zA-Z]+)\s+-\s+[A-Z]', body, re.MULTILINE)
                name = name_match.group(1) if name_match else "Package"

                if arrive_date == today:
                    arrive_label = "Today"
                elif arrive_date == today + datetime.timedelta(days=1):
                    arrive_label = "Tomorrow"
                else:
                    arrive_label = arrive_date.strftime("%A")

                deliveries.append({
                    "name": name,
                    "arrive_date": arrive_date,
                    "arrive_label": arrive_label,
                })
            except Exception as e:
                print(f"  WARNING: skipping delivery email: {e}", file=sys.stderr)
                continue

        # Sort by arrival date
        deliveries.sort(key=lambda d: d["arrive_date"])
        return deliveries

    except Exception as e:
        print(f"  WARNING: deliveries fetch failed: {e}", file=sys.stderr)
        return []


def deliveries_html(deliveries: list) -> str:
    if not deliveries:
        return ""
    rows = ""
    for d in deliveries:
        if d.get("arrive_label"):
            # Amazon shipment: name + arriving day
            detail = f'Arriving {esc(d["arrive_label"])}'
            label = esc(d["name"])
        else:
            # Manual tracking: carrier + status
            detail = esc(d["status"])
            label = esc(d["carrier"])
        rows += f"""
    <div class="pkg-row">
      <span class="pkg-icon">📦</span>
      <span class="pkg-name">{label}</span>
      <span class="pkg-sep">·</span>
      <span class="pkg-arrive">{detail}</span>
    </div>"""
    return f"""
  <div class="pkg-panel">
    <div class="pkg-label">Deliveries</div>{rows}
  </div>"""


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


# ── Build ─────────────────────────────────────────────────────────────────────

now_local = datetime.datetime.now(tz=TZ)
today = now_local.date()

# Today + next 3 weekdays
dates = []
d = today
while len(dates) < 3:
    if d.weekday() < 5:
        dates.append(d)
    d += datetime.timedelta(days=1)

all_events = collect_events(dates[0], dates[-1])
grouped = group_by_date(all_events, dates)
weather_data = fetch_weather()
deliveries = fetch_deliveries() + fetch_manual_trackings()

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


main_html = ""
for i, d in enumerate(dates):
    main_html += day_section_html(day_label(d), grouped[d], i == 0)

total_events = sum(len(grouped[d]) for d in dates)
if total_events >= 10:
    cal_density = "density-high"
elif total_events >= 6:
    cal_density = "density-mid"
else:
    cal_density = ""

wx_html = weather_html(weather_data)
pkg_html_slide = deliveries_html(deliveries) or '<div class="pkg-panel"><div class="pkg-label">No upcoming deliveries</div></div>'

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
    font-size: 1.6vw;
    line-height: 1.4;
    height: 100vh;
    overflow: hidden;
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
  #date-display, .date-display {{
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
  main {{
    flex: 0 0 50%;
    padding: 20px 36px 16px 48px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    gap: 24px;
    border-right: 2px solid var(--divider);
  }}
  .wx-panel {{
    flex: 1;
    padding: 24px 32px 16px;
    display: flex;
    flex-direction: column;
    gap: 20px;
    overflow: hidden;
  }}
  .wx-current {{
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--divider);
  }}
  .wx-now-label {{
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    color: var(--muted);
    margin-bottom: 4px;
  }}
  .wx-icon-big {{ font-size: 3.5rem; line-height: 1; }}
  .wx-temp-big {{
    font-size: 3.8rem;
    font-weight: 300;
    letter-spacing: -0.02em;
    line-height: 1.1;
  }}
  .wx-unit {{ font-size: 2rem; vertical-align: super; }}
  .wx-desc {{
    font-size: 1.3rem;
    font-weight: 500;
    color: var(--text);
  }}
  .wx-feels {{
    font-size: 0.9rem;
    color: var(--muted);
  }}
  .wx-forecast {{
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .wx-day {{
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 1rem;
  }}
  .wx-day-label {{
    color: var(--muted);
    font-weight: 600;
    text-transform: uppercase;
    font-size: 0.85rem;
    letter-spacing: 0.06em;
    min-width: 7ch;
  }}
  .wx-day-icon {{ font-size: 1.3rem; }}
  .wx-day-temps {{ display: flex; gap: 6px; align-items: baseline; }}
  .wx-hi {{ font-weight: 600; color: var(--text); }}
  .wx-lo {{ color: var(--muted); font-size: 0.9rem; }}
  .wx-noon {{
    font-size: 0.82rem;
    color: #7ec8e3;
    margin-left: 4px;
  }}
  .wx-pop {{
    font-size: 0.82rem;
    color: #90caf9;
    margin-left: 4px;
  }}
  .wx-sep {{ color: #444; margin: 0 2px; }}
  .wx-unavailable {{ color: var(--muted); font-style: italic; }}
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
  /* Density scaling — fewer gaps and smaller text when calendar is packed */
  main.density-mid .day-section {{ gap: 0; margin-bottom: -4px; }}
  main.density-mid .day-label {{ font-size: 1.0rem; margin-bottom: 4px; }}
  main.density-mid .ev-title {{ font-size: 1.0rem; }}
  main.density-mid .today .ev-title {{ font-size: 1.15rem; }}
  main.density-mid .ev-time {{ font-size: 0.85rem; }}
  main.density-mid .event-list {{ gap: 4px; }}
  main.density-mid {{ gap: 14px; }}

  main.density-high .day-section {{ gap: 0; margin-bottom: -6px; }}
  main.density-high .day-label {{ font-size: 0.85rem; margin-bottom: 2px; }}
  main.density-high .ev-title {{ font-size: 0.88rem; }}
  main.density-high .today .ev-title {{ font-size: 1.0rem; }}
  main.density-high .ev-time {{ font-size: 0.75rem; min-width: 9ch; }}
  main.density-high .event-list {{ gap: 2px; }}
  main.density-high .event {{ gap: 14px; }}
  main.density-high {{ gap: 10px; padding-top: 12px; }}

  .no-events {{
    color: var(--muted);
    font-style: italic;
    font-size: 1rem;
  }}

  .slide {{
    display: none;
    flex-direction: column;
    height: 100vh;
    overflow: hidden;
  }}
  .slide.active {{
    display: flex;
  }}
  .delivery-slide {{
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    padding: 40px 80px;
    overflow: hidden;
  }}
  .pkg-panel {{
    display: flex;
    flex-direction: column;
    gap: 20px;
    width: 100%;
    max-width: 900px;
  }}
  .pkg-label {{
    font-size: 1rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    color: var(--muted);
    margin-bottom: 8px;
  }}
  .pkg-row {{
    display: flex;
    align-items: center;
    gap: 20px;
    font-size: 2.4rem;
    padding: 16px 24px;
    background: var(--surface);
    border-radius: 12px;
    border-left: 6px solid var(--accent);
  }}
  .pkg-icon {{ font-size: 2rem; }}
  .pkg-name {{ font-weight: 600; color: var(--text); flex: 1; }}
  .pkg-sep {{ color: #444; }}
  .pkg-arrive {{ color: var(--muted); font-size: 1.8rem; }}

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
<div class="slide active" id="slide-0">
  <header>
    <div id="date-display">{today_str}</div>
    <div id="clock"></div>
  </header>
  <div class="panels">
    <main class="{cal_density}">
{main_html}
    </main>
    <div class="wx-panel">
{wx_html}
    </div>
  </div>
  <footer>Updated {build_ts}</footer>
</div>
<div class="slide" id="slide-1">
  <header>
    <div class="date-display">{today_str}</div>
    <div id="clock-2"></div>
  </header>
  <div class="delivery-slide">
{pkg_html_slide}
  </div>
  <footer>Updated {build_ts}</footer>
</div>
<script>
  (function() {{
    // Clock — runs on whichever slide is active
    function tick() {{
      var now = new Date();
      var h = now.getHours() % 12 || 12;
      var m = now.getMinutes().toString().padStart(2, '0');
      var ampm = now.getHours() < 12 ? 'AM' : 'PM';
      var t = h + ':' + m + ' ' + ampm;
      var c1 = document.getElementById('clock');
      var c2 = document.getElementById('clock-2');
      if (c1) c1.textContent = t;
      if (c2) c2.textContent = t;
    }}
    tick();
    setInterval(tick, 10000);

    // Slideshow navigation
    var slides = document.querySelectorAll('.slide');
    var current = 0;
    var TOTAL = slides.length;

    function goTo(n) {{
      slides[current].classList.remove('active');
      current = (n + TOTAL) % TOTAL;
      slides[current].classList.add('active');
    }}

    document.addEventListener('keydown', function(e) {{
      if (e.key === 'ArrowRight' || e.keyCode === 39) {{ goTo(current + 1); }}
      else if (e.key === 'ArrowLeft'  || e.keyCode === 37) {{ goTo(current - 1); }}
    }});
  }})();
</script>
</body>
</html>"""

out = DIST / "index.html"
out.write_text(html, encoding="utf-8")
print(f"Built {out} ({out.stat().st_size} bytes) — {len(all_events)} events across {len(dates)} days")

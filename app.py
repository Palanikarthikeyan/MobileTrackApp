from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "data" / "mobiletrack.sqlite3"
EMPLOYEES = [
    ("E01", "Aarav Sharma"),
    ("E02", "Maya Patel"),
    ("E03", "Aadithya V"),
    ("E04", "Priya Nair"),
    ("E05", "Kabir Singh"),
]
STALE_AFTER = timedelta(seconds=75)
MAX_DWELL_GAP = timedelta(minutes=10)
DWELL_RADIUS_METERS = 140

st.set_page_config(
    page_title="MobileTrack | Team location",
    page_icon="📍",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
      :root { --ink:#172526; --muted:#687879; --teal:#146d68; --mint:#e6f3ed; --canvas:#f4f7f4; }
      html, body, [class*="css"] { font-family:'DM Sans',sans-serif; }
      .stApp { background:var(--canvas); }
      [data-testid="stSidebar"] { background:#edf4ef; border-right:1px solid #dce7df; }
      h1,h2,h3 { font-family:'Manrope',sans-serif; color:var(--ink); letter-spacing:-.035em; }
      h1 { font-size:2.35rem !important; }
      .eyebrow { color:var(--teal); font-weight:700; font-size:.74rem; letter-spacing:.13em; text-transform:uppercase; }
      .subtle { color:var(--muted); }
      .hero-card { background:linear-gradient(120deg,#e5f2eb 0%,#f8f6ed 100%); border:1px solid #d8e8dd; border-radius:22px; padding:1.25rem 1.5rem; margin:0 0 1rem 0; }
      .pill { display:inline-block; background:#e0f0e9; color:#146d68; border-radius:99px; padding:.28rem .7rem; font-weight:700; font-size:.78rem; }
      div[data-testid="stMetric"] { background:#fff; border:1px solid #e5ebe7; padding:1rem 1.1rem; border-radius:18px; box-shadow:0 4px 14px rgba(23,37,38,.035); }
      .stButton > button { border-radius:12px; font-weight:700; }
      a { color:#146d68 !important; }
    </style>
    """,
    unsafe_allow_html=True,
)


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def init_db() -> None:
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            """CREATE TABLE IF NOT EXISTS employees (
                employee_id TEXT PRIMARY KEY,
                name TEXT NOT NULL
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS location_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_id TEXT NOT NULL REFERENCES employees(employee_id),
                client_id TEXT NOT NULL,
                client_seq INTEGER NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                accuracy_m REAL,
                recorded_at TEXT NOT NULL,
                received_at TEXT NOT NULL,
                UNIQUE(employee_id, client_id, client_seq)
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS presence (
                employee_id TEXT PRIMARY KEY REFERENCES employees(employee_id),
                client_id TEXT,
                online_reported INTEGER NOT NULL DEFAULT 0,
                sharing INTEGER NOT NULL DEFAULT 0,
                last_seen TEXT
            )"""
        )
        db.executemany(
            "INSERT OR IGNORE INTO employees(employee_id, name) VALUES (?, ?)",
            EMPLOYEES,
        )
        db.executemany(
            "INSERT OR IGNORE INTO presence(employee_id) VALUES (?)",
            [(employee_id,) for employee_id, _ in EMPLOYEES],
        )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None:
            result = result.replace(tzinfo=timezone.utc)
        return result.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def save_component_update(employee_id: str, payload: Any) -> None:
    if not isinstance(payload, dict) or payload.get("employee_id") != employee_id:
        return
    client_id = str(payload.get("client_id", ""))[:100]
    if not client_id:
        return
    received = utc_now().isoformat()
    online = bool(payload.get("online"))
    sharing = bool(payload.get("sharing"))
    with connect() as db:
        db.execute(
            """UPDATE presence
               SET client_id=?, online_reported=?, sharing=?, last_seen=?
               WHERE employee_id=?""",
            (client_id, int(online), int(sharing), received, employee_id),
        )
        for event in payload.get("events", [])[:100]:
            try:
                seq = int(event.get("seq"))
                lat = float(event.get("latitude"))
                lon = float(event.get("longitude"))
                accuracy = float(event.get("accuracy_m", 0))
                recorded_at = parse_time(str(event.get("recorded_at", "")))
            except (AttributeError, TypeError, ValueError):
                continue
            if not recorded_at or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            db.execute(
                """INSERT OR IGNORE INTO location_events
                   (employee_id, client_id, client_seq, latitude, longitude,
                    accuracy_m, recorded_at, received_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    employee_id, client_id, seq, lat, lon, accuracy,
                    recorded_at.isoformat(), received,
                ),
            )


def get_ack_seq(employee_id: str, client_id: str | None) -> int:
    if not client_id:
        return 0
    with connect() as db:
        row = db.execute(
            """SELECT COALESCE(MAX(client_seq), 0) AS seq FROM location_events
               WHERE employee_id=? AND client_id=?""",
            (employee_id, client_id),
        ).fetchone()
    return int(row["seq"])


def get_team() -> list[dict[str, Any]]:
    now = utc_now()
    with connect() as db:
        rows = db.execute(
            """SELECT e.employee_id, e.name, p.online_reported, p.sharing,
                      p.last_seen,
                      (SELECT latitude FROM location_events l
                       WHERE l.employee_id=e.employee_id
                       ORDER BY recorded_at DESC, event_id DESC LIMIT 1) AS latitude,
                      (SELECT longitude FROM location_events l
                       WHERE l.employee_id=e.employee_id
                       ORDER BY recorded_at DESC, event_id DESC LIMIT 1) AS longitude,
                      (SELECT recorded_at FROM location_events l
                       WHERE l.employee_id=e.employee_id
                       ORDER BY recorded_at DESC, event_id DESC LIMIT 1) AS location_at
               FROM employees e JOIN presence p USING(employee_id)
               ORDER BY e.employee_id"""
        ).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        seen = parse_time(item["last_seen"])
        item["fresh"] = seen is not None and now - seen <= STALE_AFTER
        item["online"] = bool(item["online_reported"]) and item["fresh"]
        item["sharing_now"] = item["online"] and bool(item["sharing"])
        output.append(item)
    return output


def distance_meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    hav = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.atan2(math.sqrt(hav), math.sqrt(1 - hav))


def format_duration(seconds: float) -> str:
    total_minutes = max(0, int(seconds // 60))
    hours, minutes = divmod(total_minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def get_location_history() -> dict[str, list[dict[str, Any]]]:
    with connect() as db:
        rows = db.execute(
            """SELECT employee_id, latitude, longitude, accuracy_m, recorded_at
               FROM location_events ORDER BY employee_id, recorded_at"""
        ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {employee_id: [] for employee_id, _ in EMPLOYEES}
    for row in rows:
        parsed = parse_time(row["recorded_at"])
        if parsed:
            grouped[row["employee_id"]].append(
                {**dict(row), "time": parsed}
            )
    return grouped


def build_visits(team: list[dict[str, Any]], history: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    now = utc_now()
    people = {item["employee_id"]: item for item in team}
    visits: list[dict[str, Any]] = []
    for employee_id, events in history.items():
        if not events:
            continue
        groups: list[list[dict[str, Any]]] = []
        for event in events:
            if not groups:
                groups.append([event])
                continue
            prior = groups[-1][-1]
            gap = event["time"] - prior["time"]
            meters = distance_meters(
                (prior["latitude"], prior["longitude"]),
                (event["latitude"], event["longitude"]),
            )
            if gap <= MAX_DWELL_GAP and meters <= DWELL_RADIUS_METERS:
                groups[-1].append(event)
            else:
                groups.append([event])
        person = people[employee_id]
        for index, group in enumerate(groups):
            first, last = group[0], group[-1]
            is_latest = index == len(groups) - 1
            end_time = last["time"]
            if is_latest and person["sharing_now"] and now - end_time < MAX_DWELL_GAP:
                end_time = min(now, end_time + MAX_DWELL_GAP)
            duration = max(0.0, (end_time - first["time"]).total_seconds())
            visits.append(
                {
                    "Employee": person["name"],
                    "Location area": f"{first['latitude']:.5f}, {first['longitude']:.5f}",
                    "Arrived": first["time"].astimezone().strftime("%b %d, %H:%M"),
                    "Time there": format_duration(duration),
                    "latitude": last["latitude"],
                    "longitude": last["longitude"],
                    "_time": last["time"],
                }
            )
    return sorted(visits, key=lambda item: item["_time"], reverse=True)


def render_header(kicker: str, title: str, description: str) -> None:
    st.markdown(
        f'<div class="eyebrow">{kicker}</div><h1>{title}</h1><p class="subtle">{description}</p>',
        unsafe_allow_html=True,
    )


def manager_dashboard() -> None:
    team = get_team()
    history = get_location_history()
    visits = build_visits(team, history)
    live = sum(person["online"] for person in team)
    sharing = sum(person["sharing_now"] for person in team)
    total_reports = sum(len(history.get(person["employee_id"], [])) for person in team)

    st.markdown(
        '<div class="hero-card"><span class="pill">TEAM OPERATIONS</span>'
        '<h2 style="margin:.55rem 0 .25rem">A clear view of today\'s field work</h2>'
        '<span class="subtle">Location reports refresh automatically while this page is open.</span></div>',
        unsafe_allow_html=True,
    )
    m1, m2, m3 = st.columns(3)
    m1.metric("Team online", f"{live} / {len(team)}")
    m2.metric("Sharing location", f"{sharing} / {len(team)}")
    m3.metric("Location reports", f"{total_reports:,}")

    st.subheader("Team map")
    points = [person for person in team if person["latitude"] is not None]
    if points:
        map_data = pd.DataFrame(
            [{"lat": p["latitude"], "lon": p["longitude"], "name": p["name"]} for p in points]
        )
        st.map(map_data, use_container_width=True)
        st.caption("Map markers show each employee's most recently received location.")
    else:
        st.info("No locations yet. Ask an employee to open Employee sharing and start location sharing.")

    st.subheader("Employee status")
    status_rows = []
    for person in team:
        seen = parse_time(person["last_seen"])
        if person["sharing_now"]:
            status = "Sharing live"
        elif person["online"]:
            status = "Online · sharing paused"
        elif seen:
            status = "Offline · last update stale"
        else:
            status = "Not connected"
        location_at = parse_time(person["location_at"])
        location_text = (
            f"{person['latitude']:.5f}, {person['longitude']:.5f}"
            if person["latitude"] is not None else "No location"
        )
        status_rows.append(
            {
                "Employee": person["name"],
                "Status": status,
                "Latest location": location_text,
                "Location updated": location_at.astimezone().strftime("%H:%M:%S") if location_at else "—",
                "Last app contact": seen.astimezone().strftime("%H:%M:%S") if seen else "—",
            }
        )
    st.dataframe(status_rows, use_container_width=True, hide_index=True)

    st.subheader("Recent location stays")
    if visits:
        display = [{k: v for k, v in row.items() if not k.startswith("_") and k not in ("latitude", "longitude")} for row in visits[:20]]
        st.dataframe(display, use_container_width=True, hide_index=True)
        for visit in visits[:8]:
            label = f"{visit['Employee']} · {visit['Location area']}"
            url = f"https://maps.google.com/?q={visit['latitude']},{visit['longitude']}"
            st.markdown(f"[{label} ↗]({url}) — there {visit['Time there']}")
    else:
        st.caption("A stay is estimated when consecutive reports are within 140 m and no more than 10 minutes apart.")


@st.fragment(run_every="15s")
def live_manager_dashboard() -> None:
    manager_dashboard()


init_db()

with st.sidebar:
    st.markdown("## 📍 MobileTrack")
    st.caption("Field team location workspace")
    mode = st.radio("Workspace", ["Manager dashboard", "Employee sharing"], label_visibility="collapsed")
    st.divider()
    if mode == "Employee sharing":
        employee_names = {name: employee_id for employee_id, name in EMPLOYEES}
        selected_name = st.selectbox("Employee", list(employee_names))
        selected_id = employee_names[selected_name]
        st.caption("Select your own profile. Do not share another employee's identity.")

if mode == "Manager dashboard":
    render_header("FIELD TEAM · LIVE VIEW", "Where is everyone?", "See the latest shared locations and how long each person has been at a stop.")
    live_manager_dashboard()
    st.caption("Online means the employee page checked in within the last 75 seconds. A stale report is shown as offline.")
else:
    render_header("EMPLOYEE · LOCATION SHARING", "Share your work location", "Your location is shared with the manager while sharing is active.")
    st.markdown(
        '<div class="hero-card"><strong>Location is private until you start.</strong><br>'
        '<span class="subtle">Your browser will ask for location permission. You can stop sharing any time. '
        'When offline, recent points are queued on this device and uploaded after reconnecting.</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown(f"**Sharing profile:** {selected_name} · `{selected_id}`")
    with connect() as db:
        presence = db.execute(
            "SELECT client_id, sharing FROM presence WHERE employee_id=?", (selected_id,)
        ).fetchone()
    prior_client_id = presence["client_id"] if presence else None
    ack_seq = get_ack_seq(selected_id, prior_client_id)
    location_component = components.declare_component(
        "mobiletrack_location_tracker",
        path=str(APP_DIR / "components" / "location_tracker"),
    )
    tracker_payload = location_component(
        employee_id=selected_id,
        employee_name=selected_name,
        ack_seq=ack_seq,
        key=f"location-tracker-{selected_id}",
        default=None,
    )
    save_component_update(selected_id, tracker_payload)
    if isinstance(tracker_payload, dict):
        st.success("Connected to MobileTrack. Keep this page open while your shift is active.")
    st.caption("Background tracking depends on your browser and device settings. Keep this page open for reliable updates.")

st.divider()
st.caption("Prototype for internal evaluation · location data is stored in a local SQLite database on this server.")

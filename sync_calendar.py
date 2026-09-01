import datetime
import hashlib
import json
import os
import sys
import urllib.request

AUTH_URL = "https://registro-tapmi-manipal.edtex.in/api//api/authenticate"
TIMETABLE_URL = "https://registro-tapmi-manipal.edtex.in/api//api/student-term-sessions-for-timetable/8a8280869e224593019e262b498e0551/true"

BASE_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://registro-tapmi-manipal.edtex.in/",
    "Origin": "https://registro-tapmi-manipal.edtex.in",
}

# Mapping course names to short display names and faculty first names
COURSE_MAPPING = {
    "foundations of psychology": ("Psychology", "Manoj"),
    "hrm 1101": ("Psychology", "Manoj"),
    "introduction to sociology": ("Sociology", "Melvin"),
    "mgt 1101": ("Sociology", "Melvin"),
    "basic mathematics – i": ("Mathematics", "Ritu"),
    "basic mathematics - i": ("Mathematics", "Ritu"),
    "ops 1101": ("Mathematics", "Ritu"),
    "basics of statistics": ("Statistics", "Sandhiya"),
    "ops 1102": ("Statistics", "Sandhiya"),
    "english language and literature - i": ("English", "Aparna"),
    "english language and literature – i": ("English", "Aparna"),
    "hrm 1102": ("English", "Aparna"),
    "working with spreadsheets": ("Spreadsheets", "Pratik"),
    "ant 1101": ("Spreadsheets", "Pratik"),
    "introduction to ai": ("AI", "Pallavi"),
    "its 1101": ("AI", "Pallavi"),
    "working in groups and team building": ("Team Building", "Arunima"),
    "hrm 1103": ("Team Building", "Arunima"),
}


def authenticate(username, password):
    payload = {
        "type": 0,
        "username": username,
        "password": password,
        "totp": "",
        "rememberMe": True,
        "version": "v1.0.0",
    }
    req = urllib.request.Request(
        AUTH_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={**BASE_HEADERS, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            token = None
            for key, val in resp.headers.items():
                if key.lower() in ("token", "authorization", "x-auth-token"):
                    if isinstance(val, str) and len(val) > 20:
                        token = val
                        break

            raw_body = resp.read().decode("utf-8")
            if not token:
                try:
                    body = json.loads(raw_body)
                    if isinstance(body, dict):
                        for k in ("id_token", "jwt", "access_token", "token"):
                            val = body.get(k)
                            if isinstance(val, str) and len(val) > 20:
                                token = val
                                break
                        if not token and isinstance(body.get("data"), dict):
                            for k in ("id_token", "jwt", "access_token", "token"):
                                val = body["data"].get(k)
                                if isinstance(val, str) and len(val) > 20:
                                    token = val
                                    break
                except Exception:
                    pass

            if not token or not isinstance(token, str):
                raise ValueError("Could not extract token from login response.")
            return token.replace("Bearer ", "").strip()
    except Exception as e:
        print(f"Authentication failed: {e}", file=sys.stderr)
        sys.exit(1)


def fetch_timetable(token):
    headers = {**BASE_HEADERS, "token": token}
    req = urllib.request.Request(TIMETABLE_URL, headers=headers)
    try:
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("data", [])
    except Exception as e:
        print(f"Error fetching timetable: {e}", file=sys.stderr)
        sys.exit(1)


def format_iso_to_ical(iso_str):
    dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    return dt.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def get_formatted_summary(item):
    if item.get("is_holiday"):
        return f"🎉 {item.get('title', 'Holiday')}"

    course_raw = (item.get("course") or "").strip().lower()
    title_raw = (item.get("title") or "").strip().lower()
    session_num = item.get("session_number")

    short_subject = None
    faculty_name = None

    # Check direct match from course name
    if course_raw in COURSE_MAPPING:
        short_subject, faculty_name = COURSE_MAPPING[course_raw]
    else:
        # Check if course code in title matches (e.g. HRM 1101)
        for code, mapping in COURSE_MAPPING.items():
            if code in title_raw:
                short_subject, faculty_name = mapping
                break

    # Fallback to API professor name if not matched
    if not faculty_name and item.get("professor"):
        prof = item["professor"].strip().split()
        faculty_name = prof[0].replace("Dr.", "").replace("Prof.", "").strip() or prof[-1]

    if not short_subject:
        short_subject = item.get("course") or item.get("title") or "Class"

    # Build: "Subject - S(session) - Faculty"
    parts = [short_subject]
    if session_num is not None:
        parts.append(f"S{session_num}")
    if faculty_name:
        parts.append(faculty_name)

    return " - ".join(parts)


def generate_ics(events, output_path="public/timetable.ics"):
    now_stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ics_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//TAPMI Timetable Sync//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:TAPMI Classes",
        "X-WR-TIMEZONE:Asia/Kolkata",
    ]

    for item in events:
        if not item.get("start") or not item.get("end"):
            continue

        dt_start = format_iso_to_ical(item["start"])
        dt_end = format_iso_to_ical(item["end"])
        raw = f"{item.get('start')}-{item.get('course')}-{item.get('session_number')}-{item.get('title')}"
        uid = hashlib.md5(raw.encode("utf-8")).hexdigest() + "@tapmi.edtex"

        summary = get_formatted_summary(item)

        desc_lines = []
        if item.get("course"):
            desc_lines.append(f"Course: {item['course']}")
        if item.get("title"):
            desc_lines.append(f"Slot: {item['title']}")
        if item.get("professor"):
            desc_lines.append(f"Faculty: {item['professor']}")
        if item.get("section"):
            desc_lines.append(f"Section: {item['section']}")
        desc = "\\n".join(desc_lines)
        location = item.get("classroom_name") or ""

        ics_lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{now_stamp}",
            f"DTSTART:{dt_start}",
            f"DTEND:{dt_end}",
            f"SUMMARY:{summary}",
            f"DESCRIPTION:{desc}",
            f"LOCATION:{location}",
            "STATUS:CONFIRMED",
            "END:VEVENT",
        ])

    ics_lines.append("END:VCALENDAR")
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\r\n".join(ics_lines))

    with open("public/index.html", "w", encoding="utf-8") as f:
        f.write("<h1>TAPMI Timetable Sync Active</h1><p><a href='timetable.ics'>Subscribe to timetable.ics</a></p>")

    print(f"Generated {output_path} with {len(events)} events formatted.")


def main():
    username = os.environ.get("EDTEX_USERNAME")
    password = os.environ.get("EDTEX_PASSWORD")

    if not username or not password:
        print("Missing credentials in environment variables.", file=sys.stderr)
        sys.exit(1)

    token = authenticate(username, password)
    events = fetch_timetable(token)

    # Merge custom events if submitted via form
    if os.path.exists("custom_events.json"):
        try:
            with open("custom_events.json", "r", encoding="utf-8") as f:
                custom_events = json.load(f)
                if isinstance(custom_events, list):
                    events.extend(custom_events)
                    print(f"Loaded {len(custom_events)} manual events.")
        except Exception as e:
            print(f"Error reading custom_events.json: {e}")

    generate_ics(events)


if __name__ == "__main__":
    main()

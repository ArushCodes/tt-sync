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
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    ),
    "Referer": "https://registro-tapmi-manipal.edtex.in/",
    "Origin": "https://registro-tapmi-manipal.edtex.in",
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

            # 1. Search response headers for the JWT
            for key, val in resp.headers.items():
                if key.lower() in ("token", "authorization", "x-auth-token"):
                    if isinstance(val, str) and len(val) > 20:
                        token = val
                        break

            # 2. Fallback to response body
            if not token:
                body = json.loads(resp.read().decode("utf-8"))
                if isinstance(body, dict):
                    for k in ("id_token", "jwt", "access_token"):
                        val = body.get(k)
                        if isinstance(val, str) and len(val) > 20:
                            token = val
                            break
                    if not token and isinstance(body.get("data"), dict):
                        val = body["data"].get("token")
                        if isinstance(val, str) and len(val) > 20:
                            token = val

            if not token or not isinstance(token, str):
                raise ValueError(
                    "Could not extract a valid string token from login response."
                )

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


def create_uid(item):
    key = f"{item.get('start')}-{item.get('course')}-{item.get('session_number')}-{item.get('title')}"
    return hashlib.md5(key.encode("utf-8")).hexdigest() + "@tapmi.edtex"


def format_iso_to_ical(iso_str):
    dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    utc_dt = dt.astimezone(datetime.timezone.utc)
    return utc_dt.strftime("%Y%m%dT%H%M%SZ")


def generate_ics(events, output_path="public/timetable.ics"):
    now_stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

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
        uid = create_uid(item)

        if item.get("is_holiday"):
            summary = f"🎉 {item.get('title', 'Holiday')}"
            desc = "Campus Holiday"
            location = ""
        else:
            course = item.get("course") or item.get("title") or "Class"
            session = (
                f" (S{item['session_number']})"
                if item.get("session_number")
                else ""
            )
            summary = f"{course}{session}"

            desc_lines = []
            if item.get("title"):
                desc_lines.append(f"Slot: {item['title']}")
            if item.get("professor"):
                desc_lines.append(f"Faculty: {item['professor']}")
            if item.get("section"):
                desc_lines.append(f"Section: {item['section']}")
            desc = "\\n".join(desc_lines)
            location = item.get("classroom_name") or ""

        ics_lines.extend(
            [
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
            ]
        )

    ics_lines.append("END:VCALENDAR")

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\r\n".join(ics_lines))

    print(f"Successfully generated {output_path} with {len(events)} events.")


def main():
    username = os.environ.get("EDTEX_USERNAME")
    password = os.environ.get("EDTEX_PASSWORD")

    if not username or not password:
        print("Missing credentials in environment variables.", file=sys.stderr)
        sys.exit(1)

    print("Logging in to EdTex...")
    token = authenticate(username, password)

    print("Fetching timetable payload...")
    events = fetch_timetable(token)

    generate_ics(events)


if __name__ == "__main__":
    main()

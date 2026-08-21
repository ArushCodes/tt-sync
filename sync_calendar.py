import datetime
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request

AUTH_URL = "https://registro-tapmi-manipal.edtex.in/api//api/authenticate"
TIMETABLE_URL = "https://registro-tapmi-manipal.edtex.in/api//api/student-term-sessions-for-timetable/8a8280869e224593019e262b498e0551/true"
CACHE_FILE = "previous_timetable.json"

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
            for key, val in resp.headers.items():
                if key.lower() in ("token", "authorization", "x-auth-token"):
                    if isinstance(val, str) and len(val) > 20:
                        token = val
                        break
            if not token:
                body = json.loads(resp.read().decode("utf-8"))
                if isinstance(body, dict):
                    for k in ("id_token", "jwt", "access_token"):
                        val = body.get(k)
                        if isinstance(val, str) and len(val) > 20:
                            token = val
                            break
            if not token or not isinstance(token, str):
                raise ValueError("Could not extract token from response.")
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


def send_whatsapp_alert(message, phone, apikey):
    if not phone or not apikey:
        return
    encoded_text = urllib.parse.quote(message)
    url = f"https://api.callmebot.com/whatsapp.php?phone={phone}&text={encoded_text}&apikey={apikey}"
    req = urllib.request.Request(url, headers={"User-Agent": "Python-Urllib"})
    try:
        urllib.request.urlopen(req)
        print("WhatsApp alert sent successfully.")
    except Exception as e:
        print(f"Failed to send WhatsApp alert: {e}")


def format_ist(iso_str):
    if not iso_str:
        return ""
    dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    ist_dt = dt.astimezone(
        datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    )
    return ist_dt.strftime("%d %b, %I:%M %p")


def detect_changes_and_notify(new_events, phone, apikey):
    if not os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(new_events, f)
        return

    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            old_events = json.load(f)
    except Exception:
        old_events = []

    def event_key(e):
        return f"{e.get('course')}_{e.get('session_number')}_{e.get('title')}"

    old_map = {event_key(e): e for e in old_events}
    new_map = {event_key(e): e for e in new_events}

    changes = []

    for k, new_e in new_map.items():
        if k not in old_map:
            if not new_e.get("is_holiday"):
                changes.append(
                    f"➕ *Added:* {new_e.get('course', new_e.get('title'))} (S{new_e.get('session_number')})\n"
                    f"📅 {format_ist(new_e.get('start'))} | Room: {new_e.get('classroom_name')}"
                )
        else:
            old_e = old_map[k]
            if (
                old_e.get("start") != new_e.get("start")
                or old_e.get("classroom_name") != new_e.get("classroom_name")
            ):
                changes.append(
                    f"🔄 *Rescheduled:* {new_e.get('course', new_e.get('title'))} (S{new_e.get('session_number')})\n"
                    f"⏰ *Old:* {format_ist(old_e.get('start'))} ({old_e.get('classroom_name')})\n"
                    f"⏰ *New:* {format_ist(new_e.get('start'))} ({new_e.get('classroom_name')})"
                )

    for k, old_e in old_map.items():
        if k not in new_map and not old_e.get("is_holiday"):
            changes.append(
                f"❌ *Removed:* {old_e.get('course', old_e.get('title'))} (S{old_e.get('session_number')}) on {format_ist(old_e.get('start'))}"
            )

    if changes:
        alert_text = (
            "📢 *TAPMI Timetable Update Detected!*\n\n" + "\n\n".join(changes)
        )
        send_whatsapp_alert(alert_text, phone, apikey)

    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(new_events, f)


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
        raw = f"{item.get('start')}-{item.get('course')}-{item.get('session_number')}-{item.get('title')}"
        uid = hashlib.md5(raw.encode("utf-8")).hexdigest() + "@tapmi.edtex"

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
            desc = f"Slot: {item.get('title')}\\nFaculty: {item.get('professor')}\\nSection: {item.get('section')}"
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

    with open("public/index.html", "w", encoding="utf-8") as f:
        f.write(
            "<h1>TAPMI Timetable Sync Active</h1><p><a"
            " href='timetable.ics'>Subscribe to timetable.ics</a></p>"
        )


def main():
    username = os.environ.get("EDTEX_USERNAME")
    password = os.environ.get("EDTEX_PASSWORD")
    phone = os.environ.get("WHATSAPP_PHONE")
    apikey = os.environ.get("WHATSAPP_APIKEY")

    if not username or not password:
        sys.exit(1)

    token = authenticate(username, password)
    events = fetch_timetable(token)
    detect_changes_and_notify(events, phone, apikey)
    generate_ics(events)


if __name__ == "__main__":
    main()

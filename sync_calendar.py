import datetime
import hashlib
import json
import os
import shutil
import sys
import urllib.request

AUTH_URL = "https://registro-tapmi-manipal.edtex.in/api//api/authenticate"
TERM_SESSIONS_BASE_URL = "https://registro-tapmi-manipal.edtex.in/api//api/student-term-sessions-for-timetable"
# Registro frontend endpoint for the signed-in student
STUDENT_TERMS_URL = "https://registro-tapmi-manipal.edtex.in/api//api/get-terms-for-student"
BATCH_TERMS_URL = "https://registro-tapmi-manipal.edtex.in/api//api/get-terms-by-batch"
TERM_SETTINGS_URL = "https://registro-tapmi-manipal.edtex.in/api//api/get-term-settings"
ACADEMIC_YEAR_TERMS_URL = "https://registro-tapmi-manipal.edtex.in/api//api/get-terms-by-academic-year"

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

# Student batch configurations with exact verified term IDs
STUDENT_PROFILES = [
    {
        "name": "IPM 1 (2026-2029)",
        "academic_batch_label": "2026-2029",
        "env_user": "EDTEX_USERNAME",
        "env_pass": "EDTEX_PASSWORD",
        "default_term_id": "8a8280869e224593019e262b498e0551",
        "ics_file": "ipm1-2026-2029.ics",
        "legacy_ics_files": ["timetable.ics"],
        "cal_name": "TAPMI Classes - IPM 1 (2026-2029)",
        "include_custom_events": True,
    },
    {
        "name": "IPM 2 (2025-2028)",
        "academic_batch_label": "2025-2028",
        "env_user": "EDTEX_USERNAME_DONNA",
        "env_pass": "EDTEX_PASSWORD_DONNA",
        "default_term_id": "8a8280869d49352c019e16ca6ca30045",
        "ics_file": "ipm2-2025-2028.ics",
        "legacy_ics_files": ["ipm25-30.ics"],
        "cal_name": "TAPMI Classes - IPM 2 (2025-2028)",
        "include_custom_events": False,
    },
]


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
        print(f"Authentication failed for {username}: {e}", file=sys.stderr)
        return None


def extract_term_list(payload):
    """Extracts a term list from Registro's common API response wrappers."""
    data = payload.get("data", []) if isinstance(payload, dict) else []
    if isinstance(data, dict):
        for key in ("terms", "data", "items", "content"):
            value = data.get(key)
            if isinstance(value, list):
                return value
        return []
    return data if isinstance(data, list) else []


def is_active_term(term):
    return isinstance(term, dict) and any(
        term.get(key) for key in ("isActive", "currentTerm", "active")
    )


def term_id_from(term):
    if not isinstance(term, dict):
        return None
    return term.get("id") or term.get("termId") or term.get("term_id")


def fetch_term_ids(token, student):
    """Return every student, batch, academic-year, and batch-year term."""
    fallback_term_id = student["default_term_id"]
    academic_batch_label = student.get("academic_batch_label")
    headers = {**BASE_HEADERS, "token": token}
    terms = []
    batch_ids = set()
    academic_year_ids = set()

    try:
        req = urllib.request.Request(STUDENT_TERMS_URL, headers=headers)
        with urllib.request.urlopen(req) as resp:
            student_terms = extract_term_list(json.loads(resp.read().decode("utf-8")))

        for term in student_terms:
            term_id = term_id_from(term)
            if term_id:
                terms.append(term_id)
            if isinstance(term, dict):
                batch = term.get("batch")
                batch_id = term.get("batchId") or term.get("batch_id")
                if not batch_id and isinstance(batch, dict):
                    batch_id = batch.get("id") or batch.get("batchId")
                if batch_id:
                    batch_ids.add(str(batch_id))

                academic_year = term.get("academicYear")
                academic_year_id = (
                    term.get("academicYearId")
                    or term.get("academic_year_id")
                )
                if not academic_year_id and isinstance(academic_year, dict):
                    academic_year_id = academic_year.get("id")
                if academic_year_id:
                    academic_year_ids.add(str(academic_year_id))
    except Exception as e:
        print(f"Notice: Student term lookup failed ({e}).")

    for batch_id in batch_ids:
        try:
            url = f"{BATCH_TERMS_URL}/{batch_id}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req) as resp:
                batch_terms = extract_term_list(json.loads(resp.read().decode("utf-8")))
            terms.extend(
                term_id for term in batch_terms
                if (term_id := term_id_from(term))
            )
            for term in batch_terms:
                if isinstance(term, dict):
                    academic_year = term.get("academicYear")
                    academic_year_id = (
                        term.get("academicYearId")
                        or term.get("academic_year_id")
                    )
                    if not academic_year_id and isinstance(academic_year, dict):
                        academic_year_id = academic_year.get("id")
                    if academic_year_id:
                        academic_year_ids.add(str(academic_year_id))
        except Exception as e:
            print(f"Notice: Batch term lookup failed for {batch_id} ({e}).")

    for academic_year_id in academic_year_ids:
        try:
            url = f"{ACADEMIC_YEAR_TERMS_URL}/{academic_year_id}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req) as resp:
                year_terms = extract_term_list(json.loads(resp.read().decode("utf-8")))
            terms.extend(
                term_id for term in year_terms
                if (term_id := term_id_from(term))
            )
        except Exception as e:
            print(f"Notice: Academic-year term lookup failed for {academic_year_id} ({e}).")

    # The student endpoint can contain only an old term. Registro's term
    # settings endpoint lists active terms by academic batch, including current
    # terms the student endpoint may omit.
    if academic_batch_label:
        try:
            req = urllib.request.Request(TERM_SETTINGS_URL, headers=headers)
            with urllib.request.urlopen(req) as resp:
                configured_terms = extract_term_list(json.loads(resp.read().decode("utf-8")))
            for term in configured_terms:
                if not isinstance(term, dict):
                    continue
                if str(term.get("academicBatchLabel", "")).strip() == academic_batch_label:
                    term_id = term_id_from(term)
                    if term_id:
                        terms.append(term_id)
        except Exception as e:
            print(f"Notice: Batch-year term lookup failed ({e}).")

    # Include the configured known term as well, since Registro can return only
    # the currently assigned term even when another term has timetable sessions.
    terms.append(fallback_term_id)
    unique_terms = list(dict.fromkeys(terms))
    print(f"Found {len(unique_terms)} available term(s): {', '.join(unique_terms)}")
    return unique_terms



def fetch_timetable(token, student):
    headers = {**BASE_HEADERS, "token": token}
    default_term_id = student["default_term_id"]
    events_by_key = {}

    for term_id in fetch_term_ids(token, student):
        timetable_url = f"{TERM_SESSIONS_BASE_URL}/{term_id}/true"
        req = urllib.request.Request(timetable_url, headers=headers)
        try:
            with urllib.request.urlopen(req) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                result = data.get("data")
                term_events = result if isinstance(result, list) else []
                print(f"Fetched {len(term_events)} class(es) from term {term_id}.")
                for item in term_events:
                    if not isinstance(item, dict):
                        continue
                    key = (
                        item.get("start"),
                        item.get("end"),
                        item.get("course"),
                        item.get("session_number"),
                        item.get("title"),
                    )
                    events_by_key[key] = item
        except Exception as e:
            print(f"Error fetching timetable for term {term_id}: {e}", file=sys.stderr)

    return list(events_by_key.values())


def format_iso_to_ical(iso_str):
    dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        # Registro returns naive timestamps in Asia/Kolkata local time.
        dt = dt.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
    return dt.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def get_formatted_summary(item):
    if item.get("is_holiday"):
        return f"🎉 {item.get('title', 'Holiday')}"

    course_raw = (item.get("course") or "").strip().lower()
    title_raw = (item.get("title") or "").strip().lower()
    session_num = item.get("session_number")

    short_subject = None
    faculty_name = None

    if course_raw in COURSE_MAPPING:
        short_subject, faculty_name = COURSE_MAPPING[course_raw]
    else:
        for code, mapping in COURSE_MAPPING.items():
            if code in title_raw:
                short_subject, faculty_name = mapping
                break

    if not faculty_name and item.get("professor"):
        prof = item["professor"].strip().split()
        faculty_name = prof[0].replace("Dr.", "").replace("Prof.", "").strip() or prof[-1]

    if not short_subject:
        short_subject = item.get("course") or item.get("title") or "Class"

    parts = [short_subject]
    if session_num is not None:
        parts.append(f"S{session_num}")
    if faculty_name:
        parts.append(faculty_name)

    return " - ".join(parts)


def generate_ics(events, output_path, cal_name="TAPMI Classes"):
    events = events or []
    now_stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ics_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//TAPMI Timetable Sync//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{cal_name}",
        "X-WR-TIMEZONE:Asia/Kolkata",
    ]

    for item in events:
        if not item or not isinstance(item, dict):
            continue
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

    print(f"Generated {output_path} with {len(events)} events formatted.")


def main():
    os.makedirs("public", exist_ok=True)

    for student in STUDENT_PROFILES:
        user = os.environ.get(student["env_user"])
        pwd = os.environ.get(student["env_pass"])

        if not user or not pwd:
            print(f"Skipping {student['name']}: Missing environment variable {student['env_user']} or {student['env_pass']}")
            continue

        print(f"Processing schedule for {student['name']}...")
        token = authenticate(user, pwd)
        if not token:
            continue

        events = fetch_timetable(token, student)
        events = events or []

        # Merge custom manual events only for your personal profile
        if student.get("include_custom_events") and os.path.exists("custom_events.json"):
            try:
                with open("custom_events.json", "r", encoding="utf-8") as f:
                    custom_events = json.load(f)
                    if isinstance(custom_events, list):
                        events.extend(custom_events)
                        print(f"Merged {len(custom_events)} custom events for {student['name']}.")
            except Exception as e:
                print(f"Error reading custom_events.json: {e}")

        output_file = os.path.join("public", student["ics_file"])
        generate_ics(events, output_file, student["cal_name"])
        for alias in student.get("legacy_ics_files", []):
            shutil.copyfile(output_file, os.path.join("public", alias))

    # Update index.html to list both download links
    with open("public/index.html", "w", encoding="utf-8") as f:
        f.write(
            "<h1>TAPMI Timetable Feeds</h1>"
            "<ul>"
            "<li><a href='ipm1-2026-2029.ics'>IPM 1 (2026-2029)</a></li>"
            "<li><a href='ipm2-2025-2028.ics'>IPM 2 (2025-2028)</a></li>"
            "</ul>"
        )


if __name__ == "__main__":
    main()

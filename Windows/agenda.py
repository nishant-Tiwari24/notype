"""The user's next meetings, read from a calendar's private link or from Google with their consent. No Windows calls."""

import base64
import calendar as months
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
import secrets
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
LARGEST = 40 * 1024 * 1024
AHEAD, BEHIND = 8 * 86400, 86400  # Seconds around now that are looked at
# Services whose meeting links may be opened with one click.
JOIN = re.compile(r"https://(?:[\w-]+\.)*(?:zoom\.us|zoomgov\.com|meet\.google\.com|teams\.microsoft\.com|teams\.live\.com|webex\.com|whereby\.com|"
                  r"meet\.jit\.si|chime\.aws|gotomeeting\.com|goto\.com|bluejeans\.com)/[^\s<>\"'\\]+", re.I)
# What a calendar's private link looks like, so a copied one is recognized.
LINK = re.compile(r"(?:https|webcal)://(?:calendar\.google\.com/calendar/ical/\S+/private-\S+\.ics|outlook\.(?:office365|office|live)\.com/\S+\.ics|"
                  r"p\d+-caldav\.icloud\.com(?:\.cn)?/published/\S+)", re.I)


class CalendarError(RuntimeError):
    """A failure that may be shown to the user. It never contains the private link."""


@dataclass(frozen=True)
class Meeting:
    id: str
    title: str
    start: float
    end: float
    link: str = ""  # To join it
    people: tuple = ()


# --- iCalendar files

def properties(text):
    """Every line of the file as (name, parameters, value), with folded lines joined."""
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        head, colon, value = line.partition(":")
        while colon and head.count('"') % 2:  # A colon inside quotes belongs to a parameter.
            more, colon, value = value.partition(":")
            head += ":" + more
        if colon:
            name, *parameters = re.split(r';(?=(?:[^"]*"[^"]*")*[^"]*$)', head)
            yield name.upper(), {key.upper(): item.strip('"') for key, _, item in (part.partition("=") for part in parameters)}, value


def plain(value):
    return re.sub(r"\\(.)", lambda found: "\n" if found[1] in "nN" else found[1], value).strip()


def moment(value):
    """(date and time, True when it is in UTC)"""
    value = value.strip()
    return (datetime.strptime(value[:8], "%Y%m%d") if len(value) == 8 else datetime.strptime(value[:15], "%Y%m%dT%H%M%S")), value.endswith("Z")


def offset(value):
    sign = -1 if value.startswith("-") else 1
    digits = value.lstrip("+-")
    return sign * (int(digits[:2]) * 3600 + int(digits[2:4]) * 60 + int(digits[4:6] or 0))


def length(value):
    found = re.fullmatch(r"\+?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    return sum(int(number or 0) * size for number, size in zip(found.groups(), (604800, 86400, 3600, 60, 1))) if found else 0


class Zones:
    """The time zones a file describes. Windows has no list that Python could use, so the file's own rules are followed."""

    def __init__(self):
        self.rules = {}  # name to [(first change, rule, seconds from UTC after it)]
        self.changes = {}

    def seconds(self, name, local):
        """The offset from UTC at this local time, or None for an unknown zone."""
        rules = self.rules.get(name)
        if not rules:
            return None
        if (name, local.year) not in self.changes:
            changes = []
            for start, rule, after in rules:
                if start.year > local.year:
                    continue
                shown = start.replace(year=max(start.year, local.year - 2)) if rule and "COUNT" not in rule else start
                changes += [(when, after) for when in repeats(shown, rule, datetime(local.year + 1, 1, 1)) or [start]] if rule else [(start, after)]
            self.changes[name, local.year] = sorted(changes)
        past = [after for when, after in self.changes[name, local.year] if when <= local]
        return past[-1] if past else rules[0][2]

    def epoch(self, local, utc, name=""):
        if utc:
            return local.replace(tzinfo=timezone.utc).timestamp()
        shift = self.seconds(name, local) if name else None
        # A time without a known zone means the time on this PC's clock.
        return local.timestamp() if shift is None else local.replace(tzinfo=timezone.utc).timestamp() - shift


def month_days(year, month, rule, start):
    """The days of one month that a rule names."""
    last = months.monthrange(year, month)[1]
    chosen = None
    if "BYMONTHDAY" in rule:
        chosen = {day if day > 0 else last + 1 + day for day in map(int, rule["BYMONTHDAY"].split(","))}
    if "BYDAY" in rule:
        named = set()
        for item in rule["BYDAY"].split(","):
            days = [day for day in range(1, last + 1) if date(year, month, day).weekday() == DAYS.index(item[-2:])]
            place = int(item[:-2] or 0)
            named |= set(days) if not place else set(days[place - 1:place] if place > 0 else days[place:place + 1 or None])
        chosen = named if chosen is None else chosen & named
    found = sorted(day for day in ({start.day} if chosen is None else chosen) if 1 <= day <= last)
    if "BYSETPOS" in rule:
        found = sorted({found[place - 1 if place > 0 else place] for place in map(int, rule["BYSETPOS"].split(",")) if abs(place) <= len(found)})
    return found


def repeats(start, rule, end, ended=lambda when: False):
    """The local times a repeating event starts, up to end. ended(when) is true after the rule's own last day."""
    every, left = max(1, int(rule.get("INTERVAL", 1))), int(rule.get("COUNT", 100_000))
    kind, in_months = rule.get("FREQ"), {int(month) for month in rule["BYMONTH"].split(",")} if "BYMONTH" in rule else None
    named = {DAYS.index(item[-2:]) for item in rule["BYDAY"].split(",")} if "BYDAY" in rule else None
    found = []

    def turns():
        clock = start.time()
        if kind in ("DAILY", "WEEKLY"):
            step = timedelta(days=every if kind == "DAILY" else 7 * every)
            first = start if kind == "DAILY" else start - timedelta(days=(start.weekday() - DAYS.index(rule.get("WKST", "MO"))) % 7)
            while True:
                for day in (first,) if kind == "DAILY" else (first + timedelta(days=number) for number in range(7)):
                    if (day.weekday() in named if named else kind == "DAILY" or day.weekday() == start.weekday()) and (not in_months or day.month in in_months):
                        yield day
                if first > end:
                    return
                first += step
        elif kind in ("MONTHLY", "YEARLY"):
            count = start.year * 12 + start.month - 1 if kind == "MONTHLY" else start.year
            while (count // 12 if kind == "MONTHLY" else count) <= end.year:
                pairs = [divmod(count, 12)] if kind == "MONTHLY" else [(count, month - 1) for month in sorted(in_months or {start.month})]
                for year, month in pairs:
                    if not in_months or month + 1 in in_months:
                        for day in month_days(year, month + 1, rule, start):
                            yield datetime.combine(date(year, month + 1, day), clock)
                count += every
        else:
            yield start
    for when in turns():
        if when < start:
            continue
        if when > end or not left or ended(when):
            break
        found.append(when)
        left -= 1
    return found


def read(text, now):
    """The meetings around now in an iCalendar file. An entry that makes no sense is skipped."""
    zones, events, stack = Zones(), [], []
    for name, parameters, value in properties(text):
        if name == "BEGIN":
            stack.append((value.upper(), {}))
            if value.upper() == "VTIMEZONE":
                zone = []
        elif name == "END" and stack:
            kind, item = stack.pop()
            try:
                if kind in ("STANDARD", "DAYLIGHT"):
                    rule = dict(part.split("=", 1) for part in item["RRULE"][0][1].upper().split(";")) if "RRULE" in item else {}
                    zone.append((moment(item["DTSTART"][0][1])[0], rule, offset(item["TZOFFSETTO"][0][1])))
                elif kind == "VTIMEZONE":
                    zones.rules[item["TZID"][0][1]] = sorted(zone, key=lambda part: part[0])
                elif kind == "VEVENT":
                    events.append(item)
            except (KeyError, ValueError, IndexError):
                continue
        elif stack:
            stack[-1][1].setdefault(name, []).append((parameters, value))
    if not events and "BEGIN:VCALENDAR" not in text[:2000].upper():
        raise CalendarError("That link does not lead to a calendar.")
    # Google names a calendar after its owner's address, which tells whose answer to an invitation counts.
    owner = next((value.strip().casefold() for name, _, value in properties(text[:4000]) if name == "X-WR-CALNAME"), "")
    moved = {}  # Occurrences that were changed on their own, which replace the one the rule would give.
    for item in events:
        if "RECURRENCE-ID" in item:
            try:
                parameters, value = item["RECURRENCE-ID"][0]
                moved.setdefault(item["UID"][0][1], set()).add(zones.epoch(*moment(value), parameters.get("TZID", "")))
            except (KeyError, ValueError):
                continue
    found = []
    for item in events:
        try:
            found += occurrences(item, zones, moved, now, owner)
        except (KeyError, ValueError, IndexError, OverflowError, OSError):
            continue
    return sorted(found, key=lambda meeting: meeting.start)


def occurrences(item, zones, moved, now, owner=""):
    first = lambda name, otherwise="": item[name][0][1] if name in item else otherwise
    parameters, value = item["DTSTART"][0]
    if len(value.strip()) == 8 or first("STATUS").upper() == "CANCELLED" or first("TRANSP").upper() == "TRANSPARENT" and "ATTENDEE" not in item:
        return []  # A whole day, called off, or marked as free time
    if "@" in owner and any(given.get("PARTSTAT", "").upper() == "DECLINED" and address.casefold().removeprefix("mailto:") == owner
                            for given, address in item.get("ATTENDEE", ())):
        return []
    zone, (local, utc) = parameters.get("TZID", ""), moment(value)
    start = zones.epoch(local, utc, zone)
    if "DTEND" in item:
        end_parameters, end_value = item["DTEND"][0]
        lasts = zones.epoch(*moment(end_value), end_parameters.get("TZID", "")) - start
    else:
        lasts = length(first("DURATION", "PT0S"))
    if "RRULE" in item and "RECURRENCE-ID" not in item:
        rule = dict(part.split("=", 1) for part in first("RRULE").upper().split(";") if "=" in part)
        ended = lambda when: False
        if "UNTIL" in rule:
            until, until_utc = moment(rule["UNTIL"])
            if len(rule["UNTIL"]) == 8:
                ended = lambda when: when.date() > until.date()
            else:
                last = zones.epoch(until, until_utc, zone)
                ended = lambda when: zones.epoch(when, utc, zone) > last
        left_out = set(moved.get(first("UID"), ()))
        for ex_parameters, ex_value in item.get("EXDATE", ()):
            left_out |= {zones.epoch(*moment(part), ex_parameters.get("TZID", "")) for part in ex_value.split(",")}
        starts = [zones.epoch(when, utc, zone) for when in repeats(local, rule, datetime.fromtimestamp(now + AHEAD + 86400), ended)]
        starts = [when for when in starts if when not in left_out]
    else:
        starts = [start]
    title = plain(first("SUMMARY")) or "Meeting"
    link = JOIN.search("\n".join(plain(part) for name in ("X-GOOGLE-CONFERENCE", "X-MICROSOFT-SKYPETEAMSMEETINGURL", "URL", "LOCATION", "DESCRIPTION")
                                 for _, part in item.get(name, ())))
    people = tuple(name for name in (given.get("CN", "") for given, _ in item.get("ATTENDEE", ())) if name and "@" not in name)
    return [Meeting(f"{first('UID')}@{when:.0f}", title, when, when + max(0, lasts), link[0] if link else "", people)
            for when in starts if now - BEHIND < when + max(0, lasts) and when < now + AHEAD]


# --- Fetching

class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, address):
        return super().redirect_request(request, response, code, message, headers, address) if address.startswith("https://") else None


REFUSED = 400, 401, 403, 404, 410  # Asking again will not help.


def fetch(address, body=None, headers=None):
    try:
        with build_opener(SafeRedirect).open(Request(address, body, {"User-Agent": "Notype", **(headers or {})}), timeout=30) as response:
            content = response.read(LARGEST + 1)
    except HTTPError as error:
        error.close()
        failure = CalendarError("The calendar did not accept the link. Copy it again." if error.code in REFUSED else
                                "The calendar service has a problem right now.")
        failure.status = error.code
        raise failure from None
    except (OSError, ValueError):
        raise CalendarError("The calendar could not be reached.") from None
    if len(content) > LARGEST:
        raise CalendarError("That calendar is too large.")
    return content


def clean_link(text):
    """The address to ask for a pasted link. Raises CalendarError for anything that cannot be a calendar's private link."""
    text = text.strip()
    if text.lower().startswith("webcal://"):
        text = "https" + text[6:]
    parts = urlsplit(text)
    if parts.scheme != "https" or not parts.hostname or re.search(r"\s", text):
        raise CalendarError("Paste the whole link. It starts with https:// and usually ends with .ics.")
    if parts.hostname == "calendar.google.com" and "/ical/" not in parts.path:
        raise CalendarError("That is the calendar's page. Copy the “Secret address in iCal format” instead.")
    if parts.hostname == "calendar.google.com" and "/public/" in parts.path:
        raise CalendarError("That is the public address. Copy the one called “Secret address in iCal format”.")
    return text


def from_link(link, now):
    return read(fetch(clean_link(link)).decode("utf-8", "replace"), now)


# --- Google, with the user's own OAuth client

SCOPE = "https://www.googleapis.com/auth/calendar.events.readonly"
CONSENT, TOKENS = "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token"
EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events?"


def read_client(text):
    """(id, secret) from the file Google Cloud lets you download for a desktop app."""
    try:
        client = json.loads(text)["installed"]
        return client["client_id"], client["client_secret"]
    except (ValueError, KeyError, TypeError):
        raise CalendarError("That is not a client file for a desktop app. In Google Cloud, create an OAuth client of the type “Desktop app” "
                            "and download its JSON.") from None


class SignIn:
    """One sign-in: open address in the browser, then hand the address the browser comes back to over to finish."""

    def __init__(self, client, port):
        self.client, self.back = client, f"http://127.0.0.1:{port}/"
        self.verifier, self.state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("=")
        self.address = CONSENT + "?" + urlencode({
            "client_id": client[0], "redirect_uri": self.back, "response_type": "code", "scope": SCOPE, "state": self.state,
            "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})

    def finish(self, path):
        """The account to store: a JSON text with everything needed to read the calendar later."""
        answer = {name: values[0] for name, values in parse_qs(urlsplit(path).query).items()}
        if not secrets.compare_digest(answer.get("state", ""), self.state) or "code" not in answer:
            raise CalendarError("Google sign-in was not completed.")
        tokens = ask_tokens({"code": answer["code"], "code_verifier": self.verifier, "redirect_uri": self.back,
                             "grant_type": "authorization_code", "client_id": self.client[0], "client_secret": self.client[1]})
        if not tokens.get("refresh_token"):
            raise CalendarError("Google did not allow lasting access. Try again and accept the calendar permission.")
        return json.dumps([*self.client, tokens["refresh_token"]])


def ask_tokens(form):
    try:
        tokens = json.loads(fetch(TOKENS, urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded"}))
    except CalendarError as error:
        if getattr(error, "status", None) in (400, 401):
            refused = CalendarError("Google no longer accepts this sign-in. Connect the calendar again.")
            refused.status = error.status
            raise refused from None
        raise
    except ValueError:
        raise CalendarError("Google returned an invalid answer.") from None
    if not isinstance(tokens, dict) or not tokens.get("access_token"):
        raise CalendarError("Google returned an invalid answer.")
    return tokens


def from_google(account, now):
    client, secret, refresh = json.loads(account)
    access = ask_tokens({"client_id": client, "client_secret": secret, "refresh_token": refresh, "grant_type": "refresh_token"})["access_token"]
    stamp = lambda seconds: datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = urlencode({"timeMin": stamp(now - BEHIND), "timeMax": stamp(now + AHEAD), "singleEvents": "true", "orderBy": "startTime", "maxResults": 250})
    try:
        items = json.loads(fetch(EVENTS + query, headers={"Authorization": "Bearer " + access}))["items"]
    except CalendarError as error:
        if getattr(error, "status", None) in REFUSED:  # The sign-in itself worked just now.
            refused = CalendarError("Google did not show the calendar. Enable the Google Calendar API in your Google Cloud project, wait a few minutes and sign in again.")
            refused.status = error.status
            raise refused from None
        raise
    except (ValueError, KeyError, TypeError):
        raise CalendarError("Google returned an invalid answer.") from None
    found = []
    for item in items:
        try:
            people = item.get("attendees", [])
            if item.get("status") == "cancelled" or any(person.get("self") and person.get("responseStatus") == "declined" for person in people):
                continue
            start, end = (datetime.fromisoformat(item[name]["dateTime"]).timestamp() for name in ("start", "end"))
            link = JOIN.search("\n".join(str(item.get(name, "")) for name in ("hangoutLink", "conferenceData", "location", "description")))
            found.append(Meeting(item["id"], str(item.get("summary") or "Meeting"), start, end, link[0] if link else "",
                                 tuple(str(person["displayName"]) for person in people if person.get("displayName") and not person.get("self"))))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue  # Such as an event that lasts a whole day
    return found


# --- Reminders

def current(meetings, now):
    """The meeting a call that starts now most likely is."""
    near = [meeting for meeting in meetings if meeting.start - 900 <= now < max(meeting.end, meeting.start + 600)]
    return min(near, key=lambda meeting: (not meeting.link and any(other.link for other in near), abs(meeting.start - now)), default=None)


def following(meetings, now):
    return next((meeting for meeting in meetings if meeting.start > now), None)


class Reminders:
    """Says each meeting once when it comes near, and once when it starts."""

    def __init__(self):
        self.said = set()

    def due(self, meetings, now, minutes):
        """[(kind, meeting)] with kind "soon" or "now"."""
        found = []
        for meeting in meetings:
            wait = meeting.start - now
            if minutes and 60 < wait <= minutes * 60 and ("soon", meeting.id, meeting.start) not in self.said:
                self.said.add(("soon", meeting.id, meeting.start))  # A meeting that was moved is said again.
                found.append(("soon", meeting))
            elif -120 < wait <= 20 and ("now", meeting.id, meeting.start) not in self.said:
                self.said |= {(kind, meeting.id, meeting.start) for kind in ("now", "soon")}
                found.append(("now", meeting))
        return found

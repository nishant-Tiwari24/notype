"""Calendars with invented meetings, in the forms Google, Outlook and iCloud write them."""

from datetime import datetime, timezone
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import agenda
from agenda import CalendarError, Meeting, Reminders, SignIn, clean_link, current, from_google, read, read_client

BERLIN = """BEGIN:VTIMEZONE
TZID:Europe/Berlin
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE
"""


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp()


def file(*events):
    return ("BEGIN:VCALENDAR\n" + BERLIN + "".join(f"BEGIN:VEVENT\nUID:{number}\n{event}\nEND:VEVENT\n" for number, event in enumerate(events))
            + "END:VCALENDAR\n").replace("\n", "\r\n")


def starts(event, now, *more):
    return [datetime.fromtimestamp(meeting.start, timezone.utc).strftime("%m-%d %H:%M") for meeting in read(file(event, *more), at(now))]


class FileTests(unittest.TestCase):
    def test_time_zones_follow_the_file_through_summer_and_winter(self):
        rule = "DTSTART;TZID=Europe/Berlin:20260105T090000\nDTEND;TZID=Europe/Berlin:20260105T093000\nRRULE:FREQ=WEEKLY;BYDAY=MO,TH"
        self.assertEqual(starts(rule, "2026-03-25 00:00"), ["03-26 08:00", "03-30 07:00"])
        self.assertEqual(starts(rule, "2026-10-24 00:00"), ["10-26 08:00", "10-29 08:00"])

    def test_a_change_that_falls_on_an_earlier_day_than_in_the_first_year(self):
        zones = agenda.Zones()
        zones.rules["New York"] = [(datetime(2007, 3, 11, 2), {"FREQ": "YEARLY", "BYMONTH": "3", "BYDAY": "2SU"}, -14400),
                                   (datetime(2007, 11, 4, 2), {"FREQ": "YEARLY", "BYMONTH": "11", "BYDAY": "1SU"}, -18000)]
        self.assertEqual([zones.seconds("New York", datetime(2027, month, 15)) for month in (1, 6, 12)], [-18000, -14400, -18000])

    def test_repeating_rules(self):
        day = "DTSTART:20260101T100000Z\nDURATION:PT30M\nRRULE:FREQ="
        for rule, now, expected in (
                ("DAILY;COUNT=3", "2026-01-02 11:00", ["01-02 10:00", "01-03 10:00"]),
                ("DAILY;INTERVAL=3", "2026-01-08 12:00", ["01-10 10:00", "01-13 10:00", "01-16 10:00"]),
                ("WEEKLY;INTERVAL=2;UNTIL=20260116T000000Z", "2026-01-10 00:00", ["01-15 10:00"]),
                ("WEEKLY;UNTIL=20260108", "2026-01-05 00:00", ["01-08 10:00"]),
                ("MONTHLY;BYDAY=2TU", "2026-05-08 00:00", ["05-12 10:00"]),
                ("MONTHLY;BYDAY=-1FR", "2026-07-28 00:00", ["07-31 10:00"]),
                ("MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1", "2026-02-24 00:00", ["02-27 10:00"]),
                ("MONTHLY;BYMONTHDAY=-1", "2026-02-25 00:00", ["02-28 10:00"]),
                ("YEARLY", "2030-12-29 00:00", ["01-01 10:00"])):
            self.assertEqual(starts(day + rule, now), expected, rule)

    def test_single_changes_and_exceptions_of_a_series(self):
        series = "DTSTART:20260105T100000Z\nDTEND:20260105T110000Z\nSUMMARY:Plan\nRRULE:FREQ=DAILY;COUNT=5\nEXDATE:20260106T100000Z"
        moved = "RECURRENCE-ID:20260107T100000Z\nDTSTART:20260107T150000Z\nDTEND:20260107T160000Z\nSUMMARY:Plan"
        text = file(series, moved).replace("UID:1", "UID:0")
        found = [datetime.fromtimestamp(meeting.start, timezone.utc).strftime("%d %H") for meeting in read(text, at("2026-01-05 00:00"))]
        self.assertEqual(found, ["05 10", "07 15", "08 10", "09 10"])

    def test_what_a_meeting_says(self):
        event = ("DTSTART:20260105T100000Z\nDTEND:20260105T110000Z\nSUMMARY:Lanterns\\, tea \\; more\n"
                 "DESCRIPTION:Join here: https://meet.google.com/abc-de\n fg-hij\\nbye https://evil.example/x\n"
                 "ATTENDEE;CN=\"Wren: Hollow\";PARTSTAT=ACCEPTED:mailto:wren@example.test\nATTENDEE;CN=odalys@example.test:mailto:odalys@example.test")
        meeting, = read(file(event), at("2026-01-05 00:00"))
        self.assertEqual((meeting.title, meeting.link, meeting.people), ("Lanterns, tea ; more", "https://meet.google.com/abc-defg-hij", ("Wren: Hollow",)))

    def test_whole_days_cancelled_and_broken_entries_are_left_out(self):
        good = "DTSTART:20260105T100000Z\nDTEND:20260105T110000Z"
        self.assertEqual(starts(good, "2026-01-05 00:00", "DTSTART;VALUE=DATE:20260105", good + "\nSTATUS:CANCELLED", "DTSTART:nonsense",
                                good + "\nRRULE:FREQ=MONTHLY;BYDAY=XX"), ["01-05 10:00"])
        with self.assertRaises(CalendarError):
            read("<html>Sign in</html>", 0)

    def test_a_declined_meeting_is_left_out_of_the_owners_calendar(self):
        text = file("DTSTART:20260310T090000Z\nDTEND:20260310T100000Z\nSUMMARY:Tea\n"
                    "ATTENDEE;PARTSTAT=DECLINED;CN=Wren:mailto:Wren@example.com\nATTENDEE;PARTSTAT=ACCEPTED:mailto:odalys@example.com")
        for owner, expected in (("wren@example.com", 0), ("odalys@example.com", 1), ("Wren's calendar", 1)):
            shown = text.replace("BEGIN:VCALENDAR", f"BEGIN:VCALENDAR\nX-WR-CALNAME:{owner}", 1)
            self.assertEqual(len(read(shown, at("2026-03-10 08:00"))), expected, owner)

    def test_an_old_daily_series_is_read_quickly(self):
        import time
        text = file(*["DTSTART;TZID=Europe/Berlin:20100105T090000\nDURATION:PT15M\nRRULE:FREQ=DAILY"] * 20)
        started = time.perf_counter()
        self.assertEqual(len(read(text, at("2026-01-05 00:00"))), 20 * 9)
        self.assertLess(time.perf_counter() - started, 5)


class LinkTests(unittest.TestCase):
    def test_only_private_calendar_links_are_taken(self):
        self.assertEqual(clean_link(" webcal://p1-caldav.icloud.com/published/2/x "), "https://p1-caldav.icloud.com/published/2/x")
        for wrong in ("", "http://calendar.example/x.ics", "https://calendar.google.com/calendar/u/0/r", "two words",
                      "https://calendar.google.com/calendar/ical/a/public/basic.ics"):
            with self.assertRaises(CalendarError):
                clean_link(wrong)
        self.assertTrue(agenda.LINK.fullmatch("https://calendar.google.com/calendar/ical/wren%40example.test/private-0123abc/basic.ics"))
        self.assertFalse(agenda.LINK.fullmatch("https://calendar.google.com/calendar/ical/wren/public/basic.ics"))


class GoogleTests(unittest.TestCase):
    def test_signing_in_checks_the_answer_and_keeps_what_is_needed(self):
        client = read_client(json.dumps({"installed": {"client_id": "id", "client_secret": "word"}}))
        with self.assertRaises(CalendarError):
            read_client('{"web": {}}')
        sign_in = SignIn(client, 5000)
        asked = {name: values[0] for name, values in parse_qs(urlsplit(sign_in.address).query).items()}
        self.assertEqual((asked["scope"], asked["redirect_uri"], asked["code_challenge_method"]), (agenda.SCOPE, "http://127.0.0.1:5000/", "S256"))
        for path in ("/?code=x&state=wrong", f"/?error=access_denied&state={sign_in.state}"):
            with self.assertRaises(CalendarError):
                sign_in.finish(path)
        with patch("agenda.fetch", return_value=b'{"access_token": "a", "refresh_token": "r"}') as fetch:
            self.assertEqual(json.loads(sign_in.finish(f"/?code=x&state={sign_in.state}")), ["id", "word", "r"])
        self.assertIn(sign_in.verifier.encode(), fetch.call_args.args[1])

    def test_a_calendar_that_google_keeps_back_says_what_to_do(self):
        refused = CalendarError("The calendar did not accept the link. Copy it again.")
        refused.status = 403
        with patch("agenda.fetch", side_effect=[b'{"access_token": "a"}', refused]), self.assertRaisesRegex(CalendarError, "Enable the Google Calendar API") as raised:
            agenda.from_google('["id", "word", "r"]', 1_800_000_000)
        self.assertEqual(raised.exception.status, 403)

    def test_events_are_read_and_declined_ones_left_out(self):
        time_of = lambda text: {"dateTime": text}
        items = [{"id": "1", "summary": "Tea", "start": time_of("2026-01-05T10:00:00+01:00"), "end": time_of("2026-01-05T11:00:00+01:00"),
                  "hangoutLink": "https://meet.google.com/abc-defg-hij", "attendees": [{"displayName": "Wren"}, {"self": True, "displayName": "Me"}]},
                 {"id": "2", "start": {"date": "2026-01-05"}, "end": {"date": "2026-01-06"}},
                 {"id": "3", "start": time_of("2026-01-05T10:00:00Z"), "end": time_of("2026-01-05T11:00:00Z"),
                  "attendees": [{"self": True, "responseStatus": "declined"}]}]
        with patch("agenda.fetch", side_effect=[b'{"access_token": "a"}', json.dumps({"items": items}).encode()]):
            meeting, = from_google('["id", "word", "r"]', at("2026-01-05 08:00"))
        self.assertEqual((meeting.title, meeting.start, meeting.link, meeting.people),
                         ("Tea", at("2026-01-05 09:00"), "https://meet.google.com/abc-defg-hij", ("Wren",)))


class ReminderTests(unittest.TestCase):
    MEETING = Meeting("1", "Tea", 10_000, 13_600)

    def test_each_meeting_is_said_once_before_and_once_at_the_start(self):
        reminders = Reminders()
        seen = [(kind, 10_000 - now) for now in range(6_000, 11_000, 20) for kind, _ in reminders.due([self.MEETING], now, 30)]
        self.assertEqual(seen, [("soon", 1800), ("now", 20)])

    def test_a_meeting_that_was_moved_is_said_again(self):
        reminders = Reminders()
        for start in (10_000, 20_000):
            meeting = Meeting("1", "Tea", start, start + 3600)
            self.assertEqual([len(reminders.due([meeting], start - 1500, 30)) for _ in range(2)], [1, 0])

    def test_a_late_start_of_the_app_still_reminds_but_never_after_the_fact(self):
        self.assertEqual(Reminders().due([self.MEETING], 9_500, 30), [("soon", self.MEETING)])
        self.assertEqual(Reminders().due([self.MEETING], 11_000, 30), [])
        self.assertEqual(Reminders().due([self.MEETING], 9_000, 0), [])

    def test_a_call_is_matched_to_the_calendar(self):
        self.assertEqual(current([self.MEETING], 9_400), self.MEETING)
        self.assertIsNone(current([self.MEETING], 5_000))
        self.assertIsNone(current([self.MEETING], 14_000))


if __name__ == "__main__":
    unittest.main()

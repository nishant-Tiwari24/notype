"""Notice that a call has started or ended: a calling app is using the microphone. Only microphone_users asks Windows."""

import re

# The start of a program or package name, and what people call it.
CALLERS = {"zoom": "Zoom", "ms-teams": "Teams", "msteams": "Teams", "teams": "Teams", "slack": "Slack", "discord": "Discord", "webex": "Webex",
           "ciscocollab": "Webex", "whatsapp": "WhatsApp", "5319275a.whatsapp": "WhatsApp", "telegram": "Telegram", "signal": "Signal",
           "skype": "Skype", "microsoft.skypeapp": "Skype", "viber": "Viber", "ringcentral": "RingCentral", "gotomeeting": "GoTo Meeting",
           "g2mcomm": "GoTo Meeting", "bluejeans": "BlueJeans", "lark": "Lark", "feishu": "Lark", "dialpad": "Dialpad", "around": "Around"}
BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "thebrowsercompany", "zen", "chromium")
# A browser uses the microphone for much more than calls, so the page has to look like one.
PAGES = {"Google Meet": r"^(?:\W*\(?\d*\)?\W*)?(?:google )?meet(?:\s[-–—:|]|$)|\bgoogle meet\b|\b[a-z]{3}-[a-z]{4}-[a-z]{3}\b", "Teams": r"microsoft teams",
         "Zoom": r"\bzoom (?:meeting|workplace|web client)\b|^zoom\b", "Webex": r"\bwebex\b", "Whereby": r"\bwhereby\b", "Jitsi": r"\bjitsi meet\b",
         "Slack": r"\bhuddle\b.*\bslack\b", "Discord": r"\bdiscord\b", "WhatsApp": r"\bwhatsapp\b.*\bcall\b", "Zoho Meeting": r"\bzoho meeting\b"}
STARTED, ENDED = "started", "ended"


def microphone_users():
    """The programs recording from a microphone at this moment, in small letters. Needs COM on the calling thread."""
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioSessionControl2, IAudioSessionManager2
    from windows_input import program_of
    found, microphones = set(), AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(1, 1)
    for number in range(microphones.GetCount()):
        manager = microphones.Item(number).Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)
        sessions = manager.GetSessionEnumerator()
        for index in range(sessions.GetCount()):
            session = sessions.GetSession(index).QueryInterface(IAudioSessionControl2)
            if session.GetState() == 1:  # Active
                found.add(program_of(session.GetProcessId()))
    return sorted(found - {""})


def calling(users, titles):
    """The name of the service a call is on, or an empty text. titles are those of the open browser windows."""
    for user in users:
        if name := next((shown for start, shown in CALLERS.items() if user.startswith(start)), ""):
            return name
    if any(user.startswith(BROWSERS) for user in users):
        return next((name for name, pattern in PAGES.items() if any(re.search(pattern, title, re.I) for title in titles)), "")
    return ""


class Watch:
    """Turns what is seen every few seconds into one start and one end for each call."""

    SURE = 3  # Seconds a call must last, so a ringtone test or a permission check is not taken for one
    GONE = 12  # Seconds without it before a call is over. Changing headsets lets go of the microphone for a moment.

    def __init__(self):
        self.source, self.since, self.seen, self.told = "", 0.0, 0.0, False

    def look(self, users, titles, now):
        """STARTED or ENDED when that has just happened, otherwise None."""
        if self.source:
            # The page's title changes as soon as the user goes to another tab, but the same browser keeps the microphone.
            still = calling(users, titles) or self.browser and any(user.startswith(BROWSERS) for user in users)
            if still:
                self.seen = now
                if not self.told and now - self.since >= self.SURE:
                    self.told = True
                    return STARTED
            elif now - self.seen >= self.GONE or not self.told:
                told, self.source, self.told = self.told, "", False
                return ENDED if told else None
            return None
        self.source = calling(users, titles)
        self.browser = bool(self.source) and not calling(users, ())
        self.since = self.seen = now
        return None

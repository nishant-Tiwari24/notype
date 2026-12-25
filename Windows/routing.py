"""Voice macros, explicit submit commands and routing to running Windows apps."""

from dataclasses import dataclass
import re

FILLER = r"(?:(?:ok(?:ay)?|hey|so|alright|now)[,.]?\s+)?(?:please\s+)?(?:can you\s+)?"
VERB = r"(?:type|write|paste|put|send|enter|search(?:\s+for)?|google)"
PRONOUN = r"(?:\s+(?:this|that|it|the following))?(?:\s+(?:thing|text|message|one))?"
PREPOSITION = r"(?:in|into|on|to|inside)"
TARGET = r"([\w][\w .+&'-]{0,40}?)"
LEADING = re.compile(r"^" + FILLER + VERB + PRONOUN + r"\s+" + PREPOSITION +
                     r"\s+(?:the\s+)?" + TARGET + r"\s*[,:;.\-–—]+\s*(.+)$", re.I)
LEADING_UNSEPARATED = re.compile(r"^" + FILLER + VERB + PRONOUN + r"\s+" + PREPOSITION +
                                 r"\s+(?:the\s+)?(.+)$", re.I)
WRAPPED = re.compile(r"^" + FILLER + VERB + r"\s+(.+?)\s+" + PREPOSITION +
                     r"\s+(?:the\s+)?" + TARGET + r"[\s.!?]*$", re.I)
# The trailing command must start its own clause, after punctuation or "then".
# Otherwise "I'll send it to Slack" or "Please don't paste this in Slack" would
# send "I'll" or "Please don't" to Slack.
TRAILING = re.compile(r"^(.+?)(?:\s*[,.;:]+\s*|(?<=[!?])\s+|\s+(?=(?:and\s+)?then\s))(?:and\s+)?(?:then\s+)?" +
                      VERB + PRONOUN +
                      r"\s+" + PREPOSITION + r"\s+(?:the\s+)?" + TARGET + r"[\s.!?]*$", re.I)

TERMINALS = ("windowsterminal", "cmd", "powershell", "pwsh", "conhost", "wt", "wezterm-gui", "alacritty", "warp", "mintty")
BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera")
WORK_CHATS = ("slack", "ms-teams", "teams")
CHATS = ("discord", "whatsapp", "whatsapp.root", "telegram", "signal", "messenger")
MAILS = ("outlook", "olk", "thunderbird", "hxoutlook")
EDITORS = ("code", "cursor", "windsurf", "devenv", "sublime_text", "pycharm64", "idea64", "webstorm64", "rider64", "zed")
AI_APPS = ("claude", "chatgpt", "copilot", "perplexity", "gemini", "grok", "deepseek", "lm studio", "ollama app", "msty", "jan")
AI_SITES = ("chatgpt", "claude", "gemini", "google gemini", "copilot", "microsoft copilot", "perplexity", "deepseek", "grok",
            "google ai studio", "le chat", "mistral ai", "poe", "notebooklm", "meta ai", "qwen chat", "kimi", "huggingchat")
WORK_TITLES = re.compile(r"\b(slack|microsoft teams)\b", re.I)
CHAT_TITLES = re.compile(r"\b(whatsapp|discord|telegram|messenger)\b", re.I)
MAIL_TITLES = re.compile(r"\b(gmail|outlook|proton mail|yahoo mail)\b", re.I)
ALIASES = {
    "terminal": TERMINALS, "command line": TERMINALS, "shell": TERMINALS,
    "command prompt": ("cmd", "conhost"), "powershell": ("powershell", "pwsh"),
    "browser": BROWSERS, "edge": ("msedge",), "vs code": ("code",),
    "visual studio code": ("code",), "vscode": ("code",),
    "word": ("winword",), "notepad": ("notepad",), "outlook": ("outlook", "olk"),
    "whatsapp": ("whatsapp",), "slack": ("slack",), "cursor": ("cursor",),
    "teams": ("ms-teams", "teams"), "microsoft teams": ("ms-teams", "teams"),
    "powerpoint": ("powerpnt",), "visual studio": ("devenv",),
}


PLACES = {"work": "Work chat", "personal": "Personal chat", "email": "Email", "code": "Code", "ai": "AI apps", "other": "Everything else"}
BROWSER_NAME = re.compile(r"(?:google chrome|microsoft edge|mozilla firefox|firefox|brave|opera|profile \d+|personal|work)$", re.I)


def ai_site(title):
    """True when a browser tab is an AI app. The site's name must stand alone in the title, first or last.

    shortcut: a tab whose title is only the conversation's name is not recognized, read the address if that matters."""
    title = re.sub(r"[\u200b\u200e]|^\(\d+\)\s*", "", title).replace("\xa0", " ").casefold()
    parts = [part.strip() for part in re.split(r"\s+[-–—|·]\s+|:\s", title)]
    while len(parts) > 1 and BROWSER_NAME.match(parts[-1]):
        parts.pop()
    known = MAIL_TITLES.search(title) or WORK_TITLES.search(title) or CHAT_TITLES.search(title)
    return parts[-1] in AI_SITES or parts[0] in AI_SITES and not known


def place(process, title, groups=None):
    """The kind of writing an app is for. groups holds the user's own choices: an app, or words in a browser tab's title."""
    process, groups = process.lower(), {name.lower(): kind for name, kind in (groups or {}).items()}
    if process in BROWSERS:
        for name, kind in groups.items():
            if name not in BROWSERS and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", title, re.I):
                return kind
        for kind, found in (("ai", ai_site(title)), ("work", WORK_TITLES.search(title)), ("personal", CHAT_TITLES.search(title)),
                            ("email", MAIL_TITLES.search(title))):
            if found:
                return kind
    if process in groups:
        return groups[process]
    for kind, apps in ("work", WORK_CHATS), ("personal", CHATS), ("email", MAILS), ("code", EDITORS), ("ai", AI_APPS):
        if process in apps:
            return kind
    return "other"


@dataclass(frozen=True)
class RunningApp:
    name: str
    handle: int


@dataclass(frozen=True)
class Route:
    text: str
    app: RunningApp | None = None
    google: bool = False

    @property
    def terminal(self):
        return self.app is not None and self.app.name.lower() in TERMINALS


def normalize(text):
    return re.sub(r"[^\w]+", " ", text.casefold()).strip()


LINE_BREAK = re.compile(r"\\\\n|\\n")  # "\\n" is a line break and "\\\\n" the characters themselves, as in C:\\notes.


def macro_rows(text):
    """The (command, replacement) entries in the stored lines, including unfinished ones."""
    for line in text.splitlines():
        if line.strip():
            command, _, payload = line.partition("=>")
            yield command.strip(), LINE_BREAK.sub(lambda match: "\n" if len(match[0]) == 2 else "\\n", payload.strip())


def rows_to_macros(rows):
    """Store entries as the lines that every version of Notype reads."""
    lines = []
    for command, payload in rows:
        if "=>" in command:
            raise ValueError("What you say cannot contain =>.")
        payload = payload.strip().replace("\\n", "\\\\n").replace("\r\n", "\n").replace("\n", "\\n")
        lines.append(f"{' '.join(command.split())} => {payload}")
    text = "\n".join(lines)
    parse_macros(text)
    return text


def parse_macros(text):
    macros = {}
    for command, payload in macro_rows(text):
        normalized = normalize(command)
        if not normalized or not payload.strip():
            raise ValueError("Each snippet needs the words you say and the text to insert.")
        if normalized in macros:
            raise ValueError("Two snippets cannot use the same words.")
        macros[normalized] = payload
    return macros


def macro_text(transcript, macros):
    return parse_macros(macros).get(normalize(transcript))


def hold_snippets(text, macros, one_line=False):
    """Swap each snippet's trigger inside a sentence for a marker. Returns the text and what the markers stand for.

    one_line leaves out snippets with line breaks, which a terminal would run as commands."""
    held = {}
    triggers = {trigger: payload for trigger, payload in parse_macros(macros).items() if not (one_line and "\n" in payload)}

    def mark(match):
        marker = f"\u27e6{len(held) + 1}\u27e7"
        if (payload := triggers.get(normalize(match[0]))) is None:
            return match[0]
        held[marker] = payload
        return marker
    if triggers and "\u27e6" not in text:
        spoken = "|".join(r"[^\w\n]{1,3}".join(map(re.escape, trigger.split())) for trigger in sorted(triggers, key=len, reverse=True))
        text = re.sub(rf"(?<!\w)(?:{spoken})(?!\w)", mark, text, flags=re.I)
    return text, held


def fill_snippets(text, held):
    """Put the snippets back exactly as stored, or return None when a marker was lost or repeated."""
    if not held:
        return text
    if any(text.count(marker) != 1 for marker in held) or text.count("\u27e6") != len(held):
        return None
    return re.sub("\u27e6\\d+\u27e7", lambda match: held.get(match[0], match[0]), text)


def split_submit(text, enabled):
    if not enabled:
        return text, False
    match = re.search(r"(?:^|[\s,.;:])(?:and\s+)?press\s+enter[.!?\s]*$", text, re.I)
    return (text[:match.start()].rstrip(" ,.;:"), True) if match else (text, False)


def candidates(text):
    text = text.strip()
    match = LEADING.match(text)
    if match:
        yield match.group(1), match.group(2)
    match = LEADING_UNSEPARATED.match(text)
    if match:
        words = match.group(1).split()
        for length in range(min(3, len(words) - 1), 0, -1):
            yield " ".join(words[:length]), " ".join(words[length:])
    match = WRAPPED.match(text)
    if match:
        yield match.group(2), match.group(1)
    match = TRAILING.match(text)
    if match:
        yield match.group(2), match.group(1)


def route_transcript(text, apps):
    for spoken, payload in candidates(text):
        payload = payload.strip(" \t\r\n\"“”'‘’ ,;:")
        if not payload:
            continue
        key = normalize(spoken)
        for suffix in (" app", " application", " window", " tab"):
            if key.endswith(suffix):
                key = key[:-len(suffix)]
        if key in ("google", "google search", "google com"):
            return Route(payload, google=True)
        names = [normalize(name).replace(" ", "") for name in ALIASES.get(key, (key,))]
        processes = [(app, re.sub(r"(?<=[a-z])(?:64|32)$", r" \g<0>", normalize(app.name).replace("_", " ")))
                     for app in apps]
        for name in names:
            for app, process in processes:
                if process.replace(" ", "") == name:
                    return Route(payload, app)
        # Whole leading words only: "sublime" matches sublime_text, "pycharm" matches pycharm64,
        # but "zoo" does not match Zoom.
        if len(key) >= 3:
            for app, process in processes:
                if process.startswith(key + " "):
                    return Route(payload, app)
    return None

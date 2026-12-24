"""Ask Notype: a spoken request becomes a draft the user approves, or a search of their own dictations."""

from dataclasses import dataclass
import json
import tkinter as tk
from tkinter import ttk

import dictionary
from prompts import ASSISTANT_PROMPT, ROMAN_PROMPT, tone
from provider import ProviderError, completion_request, completion_text, model_options
import theme
from theme import SANS, px
from transcript import safe_text


@dataclass(frozen=True)
class Action:
    kind: str  # write, find or none
    text: str


def parse(reply):
    start, end = reply.find("{"), reply.rfind("}")
    try:
        content = json.loads(reply[start:end + 1])
        kind = content["action"]
        text = content["query" if kind == "find" else "text"]
    except (ValueError, KeyError, TypeError):
        raise ProviderError("Notype did not understand the reply. Please ask again.") from None
    if kind not in ("write", "find", "none") or not isinstance(text, str) or not safe_text(text):
        raise ProviderError("Notype did not understand the reply. Please ask again.")
    return Action(kind, safe_text(text)[:20_000])


def decide(request, settings, key, snapshot):
    prompt = ASSISTANT_PROMPT.strip()
    style = tone(snapshot.place, settings.styles) if settings.match_tone else ""
    if style:
        prompt += "\n\n" + style
    if settings.roman_script and not settings.language:
        prompt += "\n" + ROMAN_PROMPT
    if settings.language:
        prompt += f"\nWrite in {settings.language} unless the speaker asks for another language."
    content = {"REQUEST": request, "SELECTED_TEXT": snapshot.selected, "CONTEXT": snapshot.nearby,
               "CUSTOM_VOCABULARY": "\n".join(dictionary.terms(settings.vocabulary)), "ABOUT_SPEAKER": settings.about.strip()}
    body = {"model": settings.cleanup_model, **model_options(settings.cleanup_model), "messages": [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps({name: text for name, text in content.items() if text}, ensure_ascii=False)}]}
    return parse(completion_text(completion_request(body, key, settings.cleanup_url), settings.cleanup_model))


class Preview:
    """The draft, beside the recording overlay. It appears without taking keyboard focus."""

    def __init__(self, root, text, shortcut, place, insert):
        self.insert = insert
        self.window = window = tk.Toplevel(root, background=theme.EDGE)
        window.withdraw()
        window.overrideredirect(True)  # Windows does not activate these when they appear.
        window.attributes("-topmost", True)
        frame = ttk.Frame(window, padding=px(20, 16))
        frame.pack(fill="both", expand=True, padx=1, pady=1)
        ttk.Label(frame, text="Your draft", style="Heading.TLabel").pack(anchor="w")
        hint = f"Nothing is sent. Edit it, then insert it here or with {shortcut}." if shortcut else "Nothing is sent. Edit it, then insert it."
        ttk.Label(frame, text=hint, style="Hint.TLabel").pack(anchor="w", pady=px(2, 10))
        lines = sum(1 + len(line) // 62 for line in text.split("\n"))
        self.text = theme.text(frame, min(14, max(3, lines)), (SANS, 11), width=62)
        self.text.insert("1.0", text)
        self.text.master.pack(fill="both", expand=True)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=px(12, 0))
        theme.button(buttons, "Insert", self.accept, "Primary.").pack(side="right")
        theme.button(buttons, "Copy", self.copy).pack(side="right", padx=px(8))
        theme.button(buttons, "Discard", self.close).pack(side="left")
        self.text.bind("<Button-1>", lambda _event: self.text.focus_force(), add="+")
        window.bind("<Escape>", lambda _event: self.close())
        window.bind("<Control-Return>", self.accept)
        window.update_idletasks()
        window.geometry("+{}+{}".format(*place(window.winfo_reqwidth(), window.winfo_reqheight())))
        window.deiconify()

    def content(self):
        return self.text.get("1.0", "end-1c").strip()

    def copy(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.content())
        self.window.update_idletasks()

    def accept(self, _event=None):
        text = self.content()
        self.close()
        if text:
            self.insert(text)
        return "break"

    def close(self):
        if self.window:
            self.window.destroy()
        self.window = None

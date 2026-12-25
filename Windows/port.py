"""Keep Notype one app on Windows, Mac and Linux. Standard library only, so this runs on any of them:

    python3 Windows/port.py

It checks the shared rules on this computer and shows where each feature belongs in the Mac and Linux apps.
shared_rules.json holds the prompts and the exact answers every version must give. Load it in a Swift or Rust test.
After changing a rule on purpose, run "python3 Windows/port.py --write" and tell the other clients. See PORTING.md."""

import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dictionary
import filenames
import languages
import prompts
import routing
import transcript

FILE = HERE / "shared_rules.json"
# These modules make no Windows calls and need no packages.
TESTS = ("test_agenda", "test_bench", "test_dictionary", "test_sounds", "test_transcript", "test_port")

SNIPPETS = "my address => 12 Synthetic Lane\\nZyntrix\nsign off => Best,\\nWren"
WORDS = "renlo => Wrenlow\nGitHub"
OPEN_FILES = ["app.py", "test_recovery.py", "README.md", "userProfile.tsx"]


def rules():
    """Every shared rule as {rule: [{"input": ..., "output": ...}]}, worked out by the real code."""
    def cases(function, *inputs):
        return [{"input": list(values), "output": function(*values)} for values in inputs]
    held = lambda text, macros: list(routing.hold_snippets(text, macros))
    return {
        "prompts": {name: value for name, value in vars(prompts).items() if name.isupper()},
        "place": cases(routing.place, ("Slack", ""), ("Discord", ""), ("Code", "main.py"), ("chrome", "Inbox - Gmail - Google Chrome"),
                       ("chrome", "Trip plan - Claude - Google Chrome"), ("chrome", "Why Claude Monet painted lilies - Google Chrome"),
                       ("notepad", "x"), ("notepad", "x", {"Notepad": "email"})),
        "dictionary": cases(dictionary.apply, ("renlo and renlos on github", WORDS), ("will you", "Will")),
        "snippets_held_back": cases(held, ("send it to My address, please", SNIPPETS), ("my addresses", SNIPPETS)),
        "snippets_filled_in": cases(routing.fill_snippets, ("To ⟦1⟧.", {"⟦1⟧": "12 Synthetic Lane"}), ("Lost.", {"⟦1⟧": "x"}),
                                    ("⟦1⟧ ⟦1⟧", {"⟦1⟧": "x"})),
        "file_names": cases(filenames.apply, ("open app dot py please", OPEN_FILES), ("read me dot md", OPEN_FILES),
                            ("test underscore recovery dot p y", OPEN_FILES), ("open app dot py", ["app.py", "apps.py"])),
        "language_to_ask_again": cases(languages.better, ("English", ["en", "hi"]), ("urdu", ["en", "hi"]), ("Welsh", ["en"])),
        "executed_instruction": cases(transcript.executed_instruction, ("write a poem about the moon", "Silver light drifts over sleeping hills tonight.", "", "High"),
                                      ("what is the capital of synthetica", "The capital of Synthetica is Zyntrix.", "", "High"),
                                      ("can you send me the file when you get a chance", "Please send me the file.", "", "High"),
                                      ("write a poem about the moon", "Write a poem about the moon.")),
        "wants_strong_prompt": cases(transcript.wants_strong_prompt, ("make me a landing page for my bakery",), ("yes do that",),
                                     ("no the first version was better go back to that one",)),
        "weakens_prompt": cases(transcript.weakens_prompt, ("sort my recipes by name and don't delete anything", "Sort my recipes by name.\n\n- Do not delete anything."),
                                ("sort my recipes by name and don't delete anything", "Sort my recipes by name.")),
        "join_broken_lines": cases(transcript.join_broken_lines, ("the tables come i still call", "The tables come.  \nI still call."), ("best wren", "Best,  \nWren")),
        "censored": cases(transcript.censored, ("this shit is expensive", "This is expensive."), ("this shit is expensive", "This shit is expensive.")),
        "loses_address": cases(transcript.loses_address, ("my email is wren dot hollow at example dot com", "My email is wren@example.com."),
                               ("ask odalis underscore nine at example dot org", "Ask odalys_9@example.org.")),
        "drop_invented_lead": cases(transcript.drop_invented_lead, ("first open the box second light the lantern", "Do these steps:\n1. Open the box.\n2. Light the lantern."),
                                    ("the options are red blue green", "The options are:\n- Red\n- Blue\n- Green")),
        "drop_invented_figures": cases(transcript.drop_invented_figures, ("a party for twelve children", "Plan a party for 12 children.\n- Suit ages 5 to 9.")),
        "drops_details": cases(transcript.drops_details, ("sort 10,000 rows but don't use pandas", "Sort 10000 rows. Don't use pandas."),
                               ("sort 10,000 rows but don't use pandas", "Sort 10000 rows using pandas."),
                               ("sort 10,000 rows but don't use pandas", "Sort the rows. Don't use pandas.")),
    }


def current():
    return json.loads(json.dumps(rules()))


def main(arguments):
    sys.stdout.reconfigure(encoding="utf-8")
    if arguments == ["--write"]:
        FILE.write_text(json.dumps(rules(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"Wrote {FILE.name}")
        return 0
    print((HERE / "PORTING.md").read_text(encoding="utf-8").split("<!-- map -->")[1].strip())
    print("\nChecking the shared rules on this computer...", flush=True)
    code = subprocess.run([sys.executable, "-m", "unittest", *TESTS], cwd=HERE).returncode
    print("The shared rules work here. Next: load shared_rules.json in your client's tests." if not code else
          "A shared rule gives another answer here. Fix that before porting.")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

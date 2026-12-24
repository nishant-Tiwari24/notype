"""Compare dictation apps on the same 20 phrases. Standard library only; it never opens a microphone or the network.

python bench.py script                         the phrases to read aloud
python bench.py template notype.txt            an empty results file with a heading for each phrase
python bench.py score notype.txt flow.txt      word error rates side by side
python bench.py times times.txt                Notype's own times, one line for each phrase

Notype writes a times file only while the NOTYPE_BENCH_TIMES variable names one. It holds seconds, never words.
Everything here is invented."""

from pathlib import Path
import re
import statistics
import sys
import unicodedata

# (kind, what to say, what should be written). Several correct spellings are separated by " | ".
PHRASES = (
    ("short chat", "hey are you free for lunch today", "Hey, are you free for lunch today?"),
    ("short chat", "running ten minutes late sorry", "Running ten minutes late, sorry. | Running 10 minutes late, sorry."),
    ("short chat", "sounds good see you there", "Sounds good, see you there."),
    ("quiet, almost whispered", "can you turn the lights off when you leave", "Can you turn the lights off when you leave?"),
    ("email", "hi dana comma thank you for sending the draft I read it last night and I only have two small comments best regards wren",
     "Hi Dana,\nThank you for sending the draft. I read it last night, and I only have two small comments.\nBest regards,\nWren | "
     "Hi Dana,\nThank you for sending the draft. I read it last night, and I only have 2 small comments.\nBest regards,\nWren"),
    ("email", "please send the signed form to the front desk before noon on thursday",
     "Please send the signed form to the front desk before noon on Thursday."),
    ("list", "for the trip we need three things a tent two sleeping bags and a first aid kit",
     "For the trip we need three things: a tent, two sleeping bags and a first aid kit. | "
     "For the trip we need three things:\n1. A tent\n2. Two sleeping bags\n3. A first aid kit | "
     "For the trip we need 3 things: a tent, 2 sleeping bags and a first aid kit."),
    ("list", "today I will water the plants pay the rent call the garage and book the dentist",
     "Today I will water the plants, pay the rent, call the garage and book the dentist."),
    ("change of mind", "let's meet on tuesday no wait wednesday at the library", "Let's meet on Wednesday at the library."),
    ("change of mind", "order six chairs actually make that eight chairs for the hall",
     "Order eight chairs for the hall. | Order 8 chairs for the hall."),
    ("change of mind", "the garden looks awful scratch that the garden needs some work", "The garden needs some work."),
    ("names and numbers", "invoice four seven two is for eighty five dollars", "Invoice 472 is for $85. | Invoice 472 is for 85 dollars."),
    ("names and numbers", "the train to marlow leaves at three forty five p m", "The train to Marlow leaves at 3:45 PM. | The train to Marlow leaves at 3:45 p.m."),
    ("names and numbers", "priya and tomas booked room two hundred and twelve", "Priya and Tomas booked room 212."),
    ("code terms", "rename the function to load settings and add a unit test",
     "Rename the function to load settings and add a unit test. | Rename the function to load_settings and add a unit test. | "
     "Rename the function to loadSettings and add a unit test."),
    ("code terms", "run git status then git push dash dash force with lease",
     "Run git status, then git push --force-with-lease."),
    ("code terms", "the api returns json with a null user id", "The API returns JSON with a null user ID. | The API returns JSON with a null user_id."),
    ("Hindi and English", "kal office mein meeting hai please time pe aana", "Kal office mein meeting hai, please time pe aana. | कल ऑफिस में मीटिंग है, प्लीज टाइम पे आना।"),
    ("Hindi and English", "mujhe lagta hai ye plan theek hai let's do it", "Mujhe lagta hai ye plan theek hai, let's do it. | मुझे लगता है ये प्लान ठीक है, let's do it."),
    ("30 seconds", "last weekend we finally cleaned out the old shed behind the house it took most of saturday because the door was stuck and "
     "nobody could find the key inside we found a broken bicycle some paint and a box of letters from the previous owner we kept the letters "
     "and gave the bicycle to a neighbour who repairs them next month we want to put in a window and a small desk so it can be a quiet place to work",
     "Last weekend we finally cleaned out the old shed behind the house. It took most of Saturday because the door was stuck and nobody "
     "could find the key. Inside we found a broken bicycle, some paint and a box of letters from the previous owner. We kept the letters "
     "and gave the bicycle to a neighbour who repairs them. Next month we want to put in a window and a small desk so it can be a quiet "
     "place to work."),
)


def words(text):
    """Lowercase words without punctuation. Marks inside a word, as in Hindi, are kept."""
    text = unicodedata.normalize("NFC", text).casefold().replace("'", "").replace("’", "")
    text = re.sub(r"^\s*(?:\d+[.)]|[-*•])\s+", "", text, flags=re.M)  # List markers are layout, not words.
    return "".join(character if unicodedata.category(character)[0] in "LMN" else " " for character in text).split()


def errors(expected, heard):
    """The fewest words to change, add or remove, and how many words were expected. Any accepted spelling may match."""
    best = None
    for version in expected.split(" | "):
        wanted, got = words(version), words(heard)
        row = list(range(len(got) + 1))
        for index, word in enumerate(wanted, 1):
            previous, row[0] = row[0], index
            for column, other in enumerate(got, 1):
                previous, row[column] = row[column], min(row[column] + 1, row[column - 1] + 1, previous + (word != other))
        if best is None or row[-1] / len(wanted) < best[0] / best[1]:
            best = row[-1], len(wanted)
    return best


def template():
    return "".join(f"## {number} ({kind})\n\n" for number, (kind, _, _) in enumerate(PHRASES, 1))


def read_results(text):
    """The text under each numbered heading."""
    parts = re.split(r"^##\s*(\d+)[^\n]*$", text.replace("\r\n", "\n").lstrip("\ufeff"), flags=re.M)
    return {int(number): body.strip() for number, body in zip(parts[1::2], parts[2::2])}


def score(results):
    """[(errors, expected words)] in phrase order. A missing phrase counts as entirely wrong."""
    return [errors(expected, results.get(number, "")) for number, (_, _, expected) in enumerate(PHRASES, 1)]


def rate(pairs):
    return 100 * sum(wrong for wrong, _ in pairs) / sum(total for _, total in pairs)


def compare(files):
    names = [Path(name).stem for name in files]
    results = [read_results(Path(name).read_text(encoding="utf-8-sig")) for name in files]
    scores = [score(result) for result in results]
    lines = [f"{'':3} {'Phrase':26}" + "".join(f"{name[:14]:>16}" for name in names)]
    for index, (kind, _, _) in enumerate(PHRASES):
        cells = ["missing" if not result.get(index + 1) else f"{100 * pairs[index][0] / pairs[index][1]:.0f}%" for result, pairs in zip(results, scores)]
        lines.append(f"{index + 1:3} {kind:26}" + "".join(f"{cell:>16}" for cell in cells))
    lines.append(f"{'':3} {'Word error rate, all':26}" + "".join(f"{rate(pairs):15.1f}%" for pairs in scores))
    return "\n".join(lines)


def times(text):
    values = [float(line) for line in text.split()]
    if not values:
        return "No times yet."
    lines = [f"{number:3}  {value:6.2f} s" for number, value in enumerate(values, 1)]
    if len(values) != len(PHRASES):
        lines.append(f"{len(values)} times for {len(PHRASES)} phrases, so the numbers may not match the phrases.")
    return "\n".join([*lines, f"Median {statistics.median(values):.2f} s, slowest {max(values):.2f} s"])


def main(arguments):
    command, files = (arguments or [""])[0], arguments[1:]
    if command == "script":
        print("\n\n".join(f"{number}. ({kind})\n{say}" for number, (kind, say, _) in enumerate(PHRASES, 1)))
    elif command == "template" and len(files) == 1:
        with open(files[0], "x", encoding="utf-8") as file:  # Never overwrites results.
            file.write(template())
    elif command == "score" and files:
        print(compare(files))
    elif command == "times" and len(files) == 1:
        print(times(Path(files[0]).read_text(encoding="utf-8")))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))

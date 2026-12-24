# How Notype for Windows looks

The idea is **the big key**: large words tell you what to do, large keys show which ones to press, and what you said
waits on a black slab below. The values are at the top of `theme.py`.

- **Color.** Beige paper, black, white, and Notype's green. Green marks the key you talk with, a switch that is on and
  keyboard focus. Mint is for copying the latest words, red for deleting, amber for focus on black.
- **Type.** EB Garamond for headings, large and tight, with one part in italic (`theme.headline("You *just* said")`).
  Figtree for everything you read or press. Special Elite only on keys and the typewriter.
- **The headline answers the state.** "Hold it. Say it." becomes "I'm listening." and "Got it. Typing." The keys go down
  while recording and the bars follow the voice.
- **Black slabs** (`theme.Slab`) hold what you just said on Home and Save settings on the settings pages. Nothing else.
- **Rows, not boxes.** Settings are rows between hairlines. Only things you can type in or scroll are white and outlined.
- **Buttons are pills, fields are not.** Each area has at most one main button: black on beige, beige on black.
- **Empty is explained.** Pass `empty=` to `theme.text` or `theme.listbox` to say what will appear there.
- **Letters is its own object:** the typewriter keeps its paper, metal and typeface.

Avoid: gradients, shadows, rounded cards around groups, and small capitals above headings.

EB Garamond, Figtree and Special Elite are free to ship; their licenses are in `Resources/Fonts`. The Mac and Linux apps
keep their own look for now. To port this one, the colors, type and rules above are all it needs.

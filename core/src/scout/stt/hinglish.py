"""Hinglish, which no speech engine has a code for (T1.8).

Hinglish is Hindi and English in one sentence, usually with the Hindi written
in Latin letters: "chrome kholo", "volume thirty kar do". Whisper has codes for
`hi` and `en` and nothing in between, so Scout has to do two things itself.

**Bias the decoder.** `HINT` goes in as the text that came before, which is the
only lever a caller has over Whisper's vocabulary. Without it the engine leans
towards English spellings of Hindi words — "cholo" for "kholo" — and the router
never matches the phrase.

**Recognise it afterwards.** A transcript Whisper labels `en` can still be
Hinglish, and `language_of` cannot tell from the code alone. `looks_hinglish`
reads the words.

The hard part is not finding Hindi words. It is not finding them in English:
"band" is a Hindi word for closed and an English word for a group of
musicians, "do" means two, "main" means I, "kal" means both yesterday and
tomorrow, and "sab" means all. A list that includes those marks "open the band
website" as Hinglish. So the words are in two groups, and one marker is only
enough when it is a word English does not have.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = [
    "AMBIGUOUS",
    "HINT",
    "STRONG",
    "looks_hinglish",
    "markers_in",
]

#: Words English does not have, so one of them is enough on its own. Drawn from
#: the commands in `F2-speech-to-text.md` §11 and the shapes they generalise:
#: an imperative ("kholo", "batao"), a light verb ("kar do", "chala do"), and
#: the words that carry a request ("mujhe", "chahiye").
STRONG: Final = frozenset(
    {
        "abhi",
        "acha",
        "achha",
        "badhao",
        "banao",
        "batao",
        "bhejo",
        "chahiye",
        "chalao",
        "chalu",
        "dikhao",
        "ghatao",
        "haan",
        "hatao",
        "jaldi",
        "kaise",
        "kaisa",
        "karo",
        "kaun",
        "khojo",
        "kholo",
        "kitna",
        "kitne",
        "kyun",
        "likho",
        "mujhe",
        "nahi",
        "nahin",
        "padho",
        "ruko",
        "samjhao",
        "sunao",
        "thoda",
        "zyada",
        "zara",
        "bandh",
        "gaana",
        "gaane",
        "khol",
        "bolo",
        "dikha",
        "wala",
        "wale",
        "waala",
    }
)

#: Words that are also English words, or close enough to appear in one. Two of
#: these make a sentence Hinglish; one does not. "Turn the volume down" has
#: none of them; "volume thirty kar do" has "kar" and "do".
#:
#: Deliberately absent: "the", which is an English article before it is a Hindi
#: past tense, and "ab", which turns "run the ab test" into Hinglish. A word
#: that appears in ordinary English prose does not belong in either list, even
#: when it is also Hindi.
AMBIGUOUS: Final = frozenset(
    {
        "aaj",
        "band",
        "bas",
        "bata",
        "chala",
        "din",
        "do",
        "hai",
        "hain",
        "kaam",
        "kal",
        "kar",
        "ke",
        "ki",
        "ko",
        "kya",
        "mera",
        "meri",
        "pe",
        "par",
        "raat",
        "sab",
        "se",
        "tha",
        "woh",
        "yeh",
    }
)

HINT: Final = (
    "chrome kholo. volume thirty kar do. gaana chala do youtube pe. "
    "mujhe python decorators samjhao. kal ka kaam kya tha. "
    "notepad band karo. mujhe screenshot chahiye. jaldi se batao. kitna time hua."
)
"""What the decoder is told came before the capture.

Whole phrases rather than a word list: Whisper is biased by text that reads
like speech, and the phrases also carry the spellings Scout's router expects
("kholo", not "cholo"). Kept short — a long prompt costs tokens on every
single decode, and these nine phrases already cover the shapes F2's evaluation
commands use.

Every phrase in here is also one `looks_hinglish` recognises, which a test
enforces: a hint that biases the decoder towards words the detector does not
know would produce transcripts labelled English in Hinglish vocabulary.
"""

_WORD: Final = re.compile(r"[a-z]+")


def markers_in(text: str) -> tuple[frozenset[str], frozenset[str]]:
    """The strong and ambiguous Hindi words found in `text`.

    Returned rather than counted so that a caller — or a failing test — can see
    *which* words decided the answer.
    """
    words = set(_WORD.findall(text.lower()))
    return frozenset(words & STRONG), frozenset(words & AMBIGUOUS)


def looks_hinglish(text: str) -> bool:
    """Whether a transcript reads as Hinglish, by its vocabulary alone.

    One word English does not have is enough. Otherwise two of the ambiguous
    ones, which is what "volume thirty kar do" has and what "turn the volume
    down" has none of.

    This is a heuristic and it is wrong in both directions: a Hinglish sentence
    made only of shared words goes unrecognised, and an English sentence about
    a band playing all day could in principle collect two ambiguous markers.
    The cost of each is small and unequal — a misread language changes which
    prompt the brain gets, not whether a command runs — which is why a
    heuristic is proportionate here, and why the router never depends on it.
    """
    strong, ambiguous = markers_in(text)
    return bool(strong) or len(ambiguous) >= 2  # noqa: PLR2004 - "two markers", stated above

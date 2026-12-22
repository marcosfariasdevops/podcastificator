"""What each AI feature is asked, in two halves: the instruction, which the user can change, and the answer format, which
the code always adds so that a changed instruction cannot break reading the answer.

The instruction in use is the show format's (`ai.prompts` in its YAML), else the one saved in Settings, else DEFAULTS.
Pure: settings and config check what the user wrote with problem(), the callers pass the instruction in use.
"""

from __future__ import annotations

MAX_LENGTH = 2000   # characters: a longer instruction leaves too little of a local model's context for the transcript

DEFAULTS = {
    "order": "List the clips in the order they were recorded.",
    "retakes": (
        "List the lines to cut: (a) false starts and retakes: a sentence the speaker abandons or gets wrong and then "
        "says again; keep the last complete take and list the earlier ones; (b) production talk meant for the people "
        "recording, not for listeners (about the recording itself, e.g. 'vou gravar de novo', 'pode cortar essa parte', "
        "'deixa eu começar de novo')."),
    "fitcuts": (
        "Pick whole lines to cut, least essential to the conversation first (asides, repetition, digressions); never "
        "the greetings at the start or the goodbye at the end."),
    "eptext": (
        "In the language the episode is spoken in, write: a short title, a description of two or three sentences, and "
        "the topics discussed, in order."),
    "names": (
        "List the proper names: people, places, organisations, brands and show names, spelled as they are normally "
        "written."),
}

ANSWER = {
    "order": ("Clips marked fixed must stay in their current positions; only movable clips may change place.\n"
              'Answer with a JSON array of the clip ids as strings, e.g. ["001", "002"], and nothing else.'),
    "retakes": ('Answer with a JSON array of objects like [{"line": 3, "why": "retake"}] where why is a word or two, '
                'such as "retake" or "production talk", and nothing else. Answer [] if nothing should be cut.'),
    "fitcuts": "Answer with a JSON array of line numbers, least essential first, and nothing else.",
    "eptext": ('Answer with a JSON object {"title": "...", "description": "...", "topics": ["...", "..."]} and nothing '
               "else."),
    "names": "Answer with a JSON array of strings and nothing else; [] if there are none.",
}


def problem(feature, text) -> str | None:
    """Why `text` cannot be the instruction of `feature`: "unknown", "empty" or "long"; None when it can."""
    if feature not in DEFAULTS:
        return "unknown"
    if not isinstance(text, str) or not text.strip():
        return "empty"
    return "long" if len(text.strip()) > MAX_LENGTH else None


def build(feature: str, about: str, material: str, instruction: str | None = None, rule: str = "") -> str:
    """The whole prompt: what the material is, the instruction, a `rule` of this request, the answer format, the
    material."""
    parts = (about, instruction or DEFAULTS[feature], rule, ANSWER[feature])
    return " ".join(p for p in parts if p) + f"\n\n{material}"

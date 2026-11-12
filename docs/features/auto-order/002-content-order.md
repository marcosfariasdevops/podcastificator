---
id: 002.2
title: Content ordering - heuristic plus optional Claude (claude-haiku-5-5) behind a seam
wave: 002
depends_on: [001.1]
---

## Goal

Add a pure module, `src/podcastifiator/contentorder.py`, that proposes a play order from the transcripts. A
heuristic always runs. When the optional `anthropic` package is installed and `ANTHROPIC_API_KEY` is set, Claude
also proposes an order. Each proposal comes back with a reason for every method that could not run. `prepare` will
call it in 003.1. This feature does not wire it into anything.

## Scope

In scope:
- `contentorder.py`.
- The optional dependency extra `llm`.
- Tests with a fake `ask` function. No test makes a network call or needs the `anthropic` package.

Not in scope:
- Calling it from `prepare`.
- Storing results in `episode.yaml`.
- `edit.md` notes. All three belong to 003.1.

## Files

- `src/podcastifiator/contentorder.py`
- `pyproject.toml`
- `uv.lock`
- `tests/test_contentorder.py`

## Steps

1. Add to `pyproject.toml`:
   ```toml
   [project.optional-dependencies]
   llm = ["anthropic>=1.0"]
   ```
   Pick a lower bound that `uv lock` resolves. If 1.x does not resolve, use the newest major it finds. Run `uv lock`
   and commit `uv.lock`. Do not add `anthropic` to the default dependencies.
2. Write `contentorder.py` with this API:
   ```python
   MODEL = "claude-haiku-5-5"

   @dataclass(frozen=True)
   class Item:
       clip_id: str
       speaker: str
       text: str            # the clip's transcript, words joined by spaces

   @dataclass
   class Proposal:
       orders: dict[str, list[str]]     # "heuristic" always; "claude" when it ran and answered well
       unavailable: dict[str, str]      # e.g. {"claude": "no API key"}

   def heuristic(items: list[Item], movable: set[str]) -> list[str]
   def claude(items: list[Item], movable: set[str], ask) -> list[str]     # raises Unavailable
   def claude_unavailable() -> str | None    # reason, or None if Claude can be asked
   def propose(items: list[Item], movable: set[str], ask=None) -> Proposal
   class Unavailable(RuntimeError): ...
   ```
   `items` comes in the current order, which is the base order. `movable` names the clips whose place was a guess
   (`alternation`, `received`). The other clips (`numbered`, `timestamp`) are fixed and keep their positions.
3. `heuristic` works on text normalised with `autocut.norm`, which lower-cases and strips accents.
   - `GREETING` = regexes `r"\bbom dia\b"`, `r"\bboa (tarde|noite)\b"`, `r"\bola\b"`, `r"\boi\b"`, `r"\bbem[- ]vindo"`.
     They are scored on the first 15 words.
   - `GOODBYE` = `r"\btchau\b"`, `r"\bate (a proxima|mais|logo|amanha)\b"`, `r"\bobrigad[oa]\b"`, `r"\bum abraco\b"`,
     `r"\bfui\b"`. They are scored on the last 15 words.
   - Scores count matches. The slots are the base-order positions of the movable clips. Fill them in order with a
     greedy pick from the remaining movable clips. A candidate's score is:
     `+3 * greeting` when the slot is position 0, `+3 * goodbye` when the slot is the last position, `-3 * goodbye`
     for any other slot, `+1` when the candidate's speaker differs from the previous clip's speaker, and `+0.5` when
     the previous clip's text ends with `?` (check the raw text, before norm) and the speakers differ.
     Break ties by base order.
   - Fixed clips never move. The result is a permutation of every clip id.
4. `claude_unavailable()` returns:
   - `"no API key"` when `os.environ.get("ANTHROPIC_API_KEY")` is empty;
   - `"anthropic not installed (uv sync --extra llm)"` when `importlib.util.find_spec("anthropic") is None`;
   - `None` otherwise.
5. `claude(items, movable, ask)` builds one prompt (a plain str). It lists every clip as
   `[<id>] <speaker>, <fixed|movable>: <text>` and asks for the clips in the order they were recorded, keeping fixed
   clips in their positions. It asks for the answer as a JSON array of the ids and nothing else.
   - It calls `answer = ask(prompt)`.
   - It parses the first `[...]` in the answer with `json.loads`.
   - The answer must be a permutation of all the ids, with every fixed clip at its base position. Otherwise it raises
     `Unavailable("claude: answer was not a valid order")`.
   - `_anthropic_ask(prompt) -> str` is the default seam. It imports `anthropic` inside the function, so a missing
     package is fine at import time. It then calls:
     ```python
     client = anthropic.Anthropic()
     r = client.messages.create(model=MODEL, max_tokens=1024, output_config={"effort": "low"},
                                messages=[{"role": "user", "content": prompt}])
     if r.stop_reason == "refusal": raise Unavailable("claude: declined")
     return "".join(b.text for b in r.content if b.type == "text")
     ```
     Wrap `anthropic.APIError` (and `APIConnectionError`) into `Unavailable(f"claude: {e.__class__.__name__}")`.
     Do not send `temperature` or `thinking`.
6. `propose(items, movable, ask=None)`:
   - always fills `orders["heuristic"]`;
   - for Claude, takes `reason = claude_unavailable()` when `ask is None`. A caller that passes an `ask` (as tests
     do) skips that check.
   - With a reason: `unavailable["claude"] = reason`.
   - Otherwise it tries `claude(items, movable, ask or _anthropic_ask)`. On `Unavailable as e` it sets
     `unavailable["claude"] = str(e)`.
   - It never raises, and it never makes a network call unless `ask` is the default and a key is set.
7. Tests in `tests/test_contentorder.py`. Every test that relies on there being no key uses
   `monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)`.
   - `test_heuristic_puts_greeting_first_and_goodbye_last`
   - `test_heuristic_keeps_fixed_clips_in_place`
   - `test_heuristic_prefers_an_answer_after_a_question`
   - `test_claude_order_is_used_when_ask_answers`: a fake `ask` returns `"Sure: [\"003\", \"001\", \"002\"]"`, and the fake records that the prompt contains every clip's text.
   - `test_claude_without_key_is_unavailable_and_never_called`: unset the key and leave `ask=None`. `unavailable["claude"] == "no API key"`. Monkeypatch `contentorder._anthropic_ask` to fail if it is called.
   - `test_claude_missing_package_is_unavailable`: set the key, and monkeypatch `importlib.util.find_spec` (as seen by the module) to return None for "anthropic".
   - `test_claude_bad_answer_falls_back_to_heuristic_only`: covers a non-permutation answer, and also a fixed clip moved.

## Acceptance

```sh
uv lock --check
uv run pytest -q tests/test_contentorder.py
uv run pytest -q tests/test_contentorder.py::test_claude_without_key_is_unavailable_and_never_called tests/test_contentorder.py::test_claude_order_is_used_when_ask_answers
uv run pytest -q
```

## Risks

- The `anthropic` SDK API can drift. Keep the call in step 5 exactly as written, and keep it in `_anthropic_ask`
  only, so no test depends on it.
- The heuristic is weak by design. The UI (003.2) shows its result as one option among several, with a guess badge.
- The prompt sends transcripts to an external API, but only when the user has set `ANTHROPIC_API_KEY` and installed
  the extra. Say so in the module docstring.

---
id: 003.2
title: Web editor Sorting selector and per-clip provenance badges
wave: 003
depends_on: [001.1, 001.2]
---

## Goal

The `podcastifiator edit` page gets a **Sorting** selector in its header and a provenance badge on every clip card.

The selector lists these options:
- **Off (as received)**: the order of the original source file names.
- One entry for each method that produced an order for this episode (timestamps, alternation, content heuristic,
  content Claude).
- The methods that could not run, shown greyed with their reason, for example
  `Content (Claude) - no API key`.

Choosing an option reorders the clip list on the page only. It is a single undoable change, so Ctrl+Z restores the
previous order. Save writes the new order to `edit.md`. The selector shows the active method, which is the method
whose order matches the page's current order, or "Custom" when none matches. An episode that has no `auto_order` in
`episode.yaml` shows no selector and no badges. Save keeps the provenance comments on the `## ` headings.

## Scope

In scope:
- `Editor` in `webui.py`: the auto-order data it is given and the `state()` fields it returns.
- Passing provenance through on save and preview.
- `webui.html`: the selector, the badges and their CSS.
- Python tests.

Not in scope:
- Changing anything in `raw/` or `episode.yaml`. The UI never renames files.
- New HTTP endpoints. Everything comes through `/api/state`, and orders apply on the page.

## Files

- `src/podcastifiator/webui.py`
- `src/podcastifiator/webui.html`
- `tests/test_webui.py`

## Steps

1. **`Editor`** gets a field `auto: autoorder.AutoOrder | None = None`. Put it last, with its default, after `out_dir`
   and before `_lengths`, so the existing positional constructors in the tests still work. `Editor.open(ep)` passes
   `ep.auto_order`, the property added in 002.1. If that property is absent, read it with
   `AutoOrder.from_yaml(ep.meta["auto_order"])` when the key exists.
2. **`Editor.sorting() -> dict | None`**: return None when `self.auto` is None. Otherwise:
   ```python
   ids = sorted(self.sources)
   options = []
   for m in autoorder.ORDER_METHODS:
       order = self.auto.orders.get(m)
       reason = self.auto.unavailable.get(m)
       if order is not None and sorted(order) != ids:
           order, reason = None, "clips changed since this order was made"
       if order is None and reason is None:
           continue
       options.append({"method": m, "label": autoorder.METHOD_LABELS[m], "order": order, "reason": None if order else reason})
   return {"options": options}
   ```
   `received` comes first, so the "Off" option leads the list.
3. **`Editor.provenance() -> dict`**: map each clip id to `{"method", "guess", "original", "clue", "text": p.describe()}`
   for the clip ids present in both `self.auto` and `self.sources`. Return `{}` when `self.auto` is None.
4. **`state()`** adds `"sorting": self.sorting()` and `"provenance": self.provenance()`.
5. **`preview()`** passes `provenance={cid: v["text"] for cid, v in self.provenance().items()} or None` to
   `editdoc.write_selection` (added in 001.2). The edit.md that Save writes then keeps the heading comments. Do not
   pass a `note`: once the user picks or saves an order, the order is theirs.
6. **`webui.html`**:
   - **State.** Add `sorting:null` and `provenance:{}` to `S`, and fill them in the load code (around
     `S.saved = snapshot()`).
   - **Selector.** When `S.sorting` is set, render `<label class="sort">Sorting <select id="sort">…</select></label>`
     inside `.acts`, before the Undo button. Each option has `value=method`, and the label is `opt.label`. An option
     with no order is `disabled`, and its text is `${label} - ${reason}`. Compute the active method:
     `const active = S.sorting.options.find(o => o.order && o.order.join() === S.order.join())?.method`. If there
     is no match, add a disabled, selected `<option value="">Custom</option>` at the top.
   - **Change handler.** On `change` of `#sort`, run
     `change(() => { S.order = [...opt.order]; })`. `change()` already pushes the undo snapshot, so Ctrl+Z and the
     Undo button restore the previous order. Leave dropped clips and cuts untouched.
     - "One click off, one click back on": choosing Off and then the previous method returns to that method's order.
     - If the user is on Custom, choosing Off and then pressing Ctrl+Z returns to the custom order.
   - **Badges.** In each section's margin column, next to the `.cid`, when `S.provenance[cid]` exists, render
     `<span class="badge ${p.guess ? 'guess' : ''}" title="${esc(p.text)}">${esc(p.method)}</span>`. Keep both
     themes' tokens: add `--warn` to `:root` and to both dark blocks (for example `#9a6400` light and `#e8b04a`
     dark). `.badge` is a small pill in `var(--mute)`, and `.badge.guess` uses `var(--warn)`. Escape everything
     with `esc`.
   - Add one line to the existing `.hint` text: "Sorting reorders clips on the page only; Save writes it."
7. **Tests** in `tests/test_webui.py`. Reuse the `editor` fixture and the `clips3()` helper. Build an
   `AutoOrder` by hand: received `["002","001","003"]`, alternation `["001","002","003"]`,
   `unavailable={"timestamp": "1 file(s) have no clue: g.mp3", "claude": "no API key", "heuristic": "runs in prepare"}`,
   and placements for 001, 002 and 003.
   - `test_state_offers_sorting_orders_and_greyed_reasons`: the methods come in order received, timestamp,
     alternation, heuristic, claude. The timestamp, heuristic and claude options have `order is None` and a
     reason.
   - `test_state_without_auto_order_has_no_sorting_and_no_badges`: `sorting is None` and `provenance == {}`.
   - `test_an_order_that_no_longer_fits_the_clips_is_greyed`: alternation lists a missing id, which gives the
     reason `clips changed since this order was made`.
   - `test_state_has_provenance_per_clip`
   - `test_save_keeps_provenance_comments_on_headings`: after `editor.save(...)`, every heading has `<!-- order:`
     and `editdoc.selection` round-trips.
   - `test_page_has_the_sorting_selector`: `webui.PAGE.read_text()` contains `id="sort"`, `class="badge`, and
     `S.order = [...`.

## Acceptance

```sh
uv run pytest -q tests/test_webui.py
uv run pytest -q tests/test_webui.py::test_state_offers_sorting_orders_and_greyed_reasons tests/test_webui.py::test_save_keeps_provenance_comments_on_headings
grep -q 'id="sort"' src/podcastifiator/webui.html
uv run pytest -q
```

## Risks

- The JavaScript is not unit-tested. Exercise it by hand with `podcastifiator edit` on an episode made by `new`
  from mixed files.
- Selecting from a `<select>` that is re-rendered on every `render()` can lose focus. Re-render after the change,
  as every other control does.
- 003.1 runs in parallel and is the one that adds `heuristic` and `claude` orders. This page only reads whatever
  `auto_order.orders` holds, so it works whichever of the two merges first.

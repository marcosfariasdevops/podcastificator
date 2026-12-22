"""The editor by keyboard: the current word and the selection, listening to the whole episode, find and redo. The page's own
functions run in node, over two clips and a dropped one."""
import json
import re
import shutil
import subprocess

import pytest

from podcastificator import i18n, webui

PAGE = webui.PAGE.read_text(encoding="utf-8")
SETUP = """
const LANG = 'en', I18N = %s;
const w = (line, ...ts) => ts.map(t => ({ t, line, s:0, e:0 }));
const clip = (...ls) => { const words = ls.flat(); words.forEach((x, i) => { x.s = i; x.e = i + .5; }); return { words, speaker:'Host', duration:words.length }; };
const S = { order:['001', '002', '003'], dropped:new Set(['002']), text:{}, undo:[], redo:[], msg:'', at:{ cid:'001', i:0 }, from:null,
  clips:{ '001':clip(w(0, 'Bom', 'dia,', 'Cuité.'), w(1, 'Hoje', 'é')), '002':clip(w(0, 'fora')), '003':clip(w(0, 'Até', 'logo', 'hoje', 'e', 'sempre')) },
  cut:{ '001':new Set(), '002':new Set(), '003':new Set() } };
let said = '', column = null;
const say = s => { said = s; }, changed = () => {}, markAt = () => {}, editWord = () => {};
let wordEl = () => null;
const press = (key, more = {}) => wordKey({ key, target:{ matches:() => true }, preventDefault() {}, ...more });
const where = () => [S.at.cid, S.at.i, S.from];
const out = x => console.log(JSON.stringify(x));
"""


def js(name: str) -> str:
    """One top-level function or const of the page, as written there."""
    lines = PAGE[re.search(rf"^(?:const {name} = |function {name}\()", PAGE, re.M).start():].split("\n")
    for n in range(1, len(lines)):
        text = "\n".join(lines[:n])
        if text.count("{") == text.count("}") and text.count("(") == text.count(")") and re.search(r"[;}]\s*(//.*)?$", text):
            return text
    raise LookupError(name)


def run(tmp_path, names: str, script: str) -> list:
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    catalogue = json.loads((i18n.DIR / "en.json").read_text(encoding="utf-8"))
    source = "\n".join([SETUP % json.dumps(catalogue), i18n.HELPERS, *map(js, names.split()), script])
    (tmp_path / "t.js").write_text(source, encoding="utf-8")
    done = subprocess.run([node, str(tmp_path / "t.js")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return [json.loads(line) for line in done.stdout.splitlines()]


KEYS = "isCut wt range lines hasWords checkAt sayWord nextWord moveAt cutAt wordKey setCut editNow change swap undo snapshot"


def test_the_arrows_move_by_word_and_line_across_lines_and_clips(tmp_path):
    got = run(tmp_path, KEYS, """
for (const k of ['ArrowRight', 'ArrowRight', 'ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowUp', 'End', 'ArrowRight', 'Home', 'ArrowLeft']) { press(k); out(where()); }
S.at = { cid:'003', i:4 }; press('ArrowRight'); out(where()); press('ArrowDown'); out(where());
S.at = { cid:'001', i:0 }; press('ArrowUp'); out(where()); out(said);""")
    assert got == [["001", 1, None], ["001", 2, None], ["001", 4, None], ["003", 2, None], ["001", 4, None], ["001", 2, None],
                   ["001", 2, None], ["001", 3, None], ["001", 3, None], ["001", 2, None],   # the dropped clip is skipped
                   ["003", 4, None], ["003", 4, None], ["001", 0, None], "Bom, kept"]


def test_shift_selects_inside_the_clip_and_one_key_cuts_or_restores_it_as_one_change(tmp_path):
    got = run(tmp_path, KEYS, """
const cuts = () => [...S.cut['001']].sort();
S.at = { cid:'001', i:3 }; const before = snapshot();
press('ArrowRight', { shiftKey:true }); out(said); press('ArrowRight', { shiftKey:true }); press('ArrowDown', { shiftKey:true }); out(where());
press('Delete'); out([cuts(), S.undo.length, said]);
press('Enter', { repeat:true }); out(cuts());
press('Enter'); out([cuts(), said]);
S.cut['001'].add(3); press('Delete'); out(cuts());           // partly cut: cuts the rest
undo(); S.cut['001'].delete(3); undo(); undo(); out(snapshot() === before);
press('Escape'); out(where()); press('Delete'); out([cuts(), said]);
out([press('a'), press('Delete', { ctrlKey:true }), press('Escape')]);""")
    assert got == ["é, 2 words selected", ["001", 4, 3], [[3, 4], 1, "2 words cut"], [3, 4], [[], "2 words restored"], [3, 4], True,
                   ["001", 4, None], [[4], "é, cut"], [False, False, False]]


def test_the_current_word_moves_on_when_its_clip_is_dropped(tmp_path):
    got = run(tmp_path, KEYS, """
S.at = null; checkAt(); out(where());
S.at.i = 3; checkAt(); out(where());
S.dropped.add('001'); checkAt(); out(where());
S.at.i = 2; S.dropped = new Set(['003']); checkAt(); out(where());
S.dropped = new Set(S.order); checkAt(); out(S.at);""")
    assert got == [["001", 0, None], ["001", 3, None], ["003", 0, None], ["002", 0, None], None]


def test_a_selection_whose_start_is_gone_after_a_new_prepare_is_dropped(tmp_path):
    got = run(tmp_path, KEYS, """
S.at = { cid:'001', i:4 }; press('ArrowLeft', { shiftKey:true }); press('ArrowLeft', { shiftKey:true }); out(where());
S.clips['001'].words.length = 3; checkAt(); out(where());""")
    assert got == [["001", 2, 4], ["001", 2, None]]
    assert "from:null, textEdited:false" in PAGE[PAGE.index("async function load() {"):]


def test_the_page_has_one_tab_stop_for_the_words_and_lists_its_shortcuts():
    assert 'tabindex' not in re.search(r'<span class="w \$.*?</span>', PAGE, re.S)[0]     # markAt gives it to the current word only
    assert 'id="say" class="sr" role="status" aria-live="polite"' in PAGE
    assert 'popovertarget="keys"' in PAGE
    listed = re.search(r'<div id="keys" popover.*?</dl></div>', PAGE, re.S)[0]
    for key in ("← →", "↑ ↓", "edges_k", "extend_k", "cut_k", "F2", "space_k", "esc_k", "Ctrl+F", "Ctrl+Z", "redo_keys", "Ctrl+S"):
        assert key in listed


PLAY = "isCut nextKept playWord playEpisode clipEnd space pause stop wholeLabel"
PLAYER = """
const events = [], timers = [], source = cid => events.push(`load ${cid}`), listen = cid => events.push(`listen ${cid}`);
let playing = null, pausedAt = null, stopAt = null, whole = false, gapT = null, held = null, cur = '001', SP = null, visible = true;
S.gap = 0.35; S.now = null; wordEl = a => a;
const au = { currentTime:0, pause() {} }, document = { activeElement:{ matches:() => false } };
const markNow = () => {}, markPlay = () => {}, follow = () => {}, sayWord = () => {}, inView = () => visible, setAt = (cid, i) => { S.at = { cid, i }; };
const setTimeout = (fn, ms) => { timers.push([fn, ms]); return timers.length; }, clearTimeout = () => {};
function playFrom(cid, t, end, episode) { gapT = null; playing = cid; pausedAt = null; whole = episode; events.push([cid, t]); }
const gapOver = () => { const [fn, ms] = timers.pop(); gapT = null; fn(); return ms; };
"""


def test_the_episode_plays_across_clips_skips_dropped_ones_and_stops_at_the_end(tmp_path):
    got = run(tmp_path, PLAY, PLAYER + """
S.cut['001'] = new Set([0, 1]); S.cut['003'] = new Set([0]);
playEpisode(); clipEnd(); clipEnd(); out([playing, timers.length, wholeLabel()]);
out(gapOver()); out(events); clipEnd(); out([playing, whole, timers.length, wholeLabel()]);""")
    assert got == [["001", 1, "Pause"], 350, [["001", 2], "load 003", ["003", 1]], [None, False, 0, "▶ Listen to episode"]]


def test_an_edit_in_the_gap_counts_and_a_clip_alone_stops_at_its_end(tmp_path):
    got = run(tmp_path, PLAY, PLAYER + """
playEpisode(); clipEnd(); S.dropped = new Set(['003']); gapOver(); out(events.at(-1));   // restored and dropped while the gap ran
playing = '001'; whole = false; clipEnd(); out([playing, timers.length]);
S.cut['001'] = new Set([0, 1, 2, 3, 4]); S.dropped = new Set(['002', '003']); events.length = 0; playEpisode(); out(events);""")
    assert got == [["002", 0], [None, 0], []]


def test_play_starts_at_the_current_word_in_view_else_at_the_clip_on_top_and_resumes_where_it_paused(tmp_path):
    got = run(tmp_path, PLAY, PLAYER + """
S.at = { cid:'001', i:3 }; space(); out(events.at(-1));
S.now = { cid:'001', i:4 }; space(); out([playing, S.at]);
visible = false; space(); out(events.at(-1));                     // scrolled away since the pause: still there
stop(); S.at = { cid:'001', i:1 }; cur = '003'; space(); out(events.at(-1));
playing = '001'; whole = false; space(); space(); out(events.at(-1));      // a clip's Listen, paused, goes on with Space
playing = '001'; whole = false; space(); S.at = { cid:'001', i:2 }; visible = true; space(); out(events.at(-1));""")
    assert got == [["001", 3], [None, {"cid": "001", "i": 4}], ["001", 4], ["003", 0], "listen 001", ["001", 2]]


def test_a_pause_is_forgotten_once_the_episode_plays_again(tmp_path):
    stub = re.search(r"function playFrom.*\n", PLAYER)[0]
    got = run(tmp_path, PLAY + " playFrom", PLAYER.replace(stub, "") + """
Object.assign(au, { readyState:1, play() { events.push([playing, au.currentTime]); } });
S.now = { cid:'001', i:3 }; playing = '001'; whole = true; space();   // paused on a word
visible = false; space(); out(events.at(-1));                         // goes on from it
stop(); cur = '003'; space(); out(events.at(-1));                     // stopped and scrolled away: the clip on top
stop(); playing = '003'; whole = false; pause(); playEpisode(); out(events.at(-1));   // a clip's own pause holds no word
stop(); playing = '003'; whole = false; pause(); stop(); space(); out(events.at(-1));""")
    assert got == [["001", 3], ["003", 0], ["003", 0], ["003", 0]]


def test_the_page_is_told_the_gap_and_says_what_the_preview_leaves_out(tmp_path, prepared_guest):
    from test_webui import split_editor
    ep, ed = split_editor(tmp_path, prepared_guest)
    assert ed.state()["gap"] == ep.fmt.edit.gap
    for lang, words in {"en": ("loudness", "auto fix", "speed to fit"), "pt-BR": ("volume", "correção automática", "acelera")}.items():
        assert all(w in i18n.t("editor.play.episode_title", lang) for w in words)
    assert 'id="playall" title="${th(\'editor.play.episode_title\')}"' in PAGE


FIND = "wt hasWords fold bare search"


def test_a_phrase_is_found_over_two_lines_whatever_its_case_and_accents_but_not_over_two_clips(tmp_path):
    got = run(tmp_path, FIND, """
const at = q => search(q).map(h => [h.cid, h.a, h.b]);
S.cut['001'].add(3);                                              // struck text counts too
out(at('cuite hoje')); out(at('  DIA   CUITÉ ')); out(at('é até')); out(at('hoje'));
out(at('dia, c')); out(at('dia; c')); out(at('fora')); out(at('  ')); out(at('?'));
S.text = { '001':{ 0:'Xique-Xique da Serra' } }; out(at('serra dia')); out(at('xique-x')); out(at('xique')); out(at('bom'));""")
    assert got == [[["001", 2, 3]], [["001", 1, 2]], [], [["001", 3, 3], ["003", 2, 2]],
                   [["001", 1, 2]], [], [], [], [],
                   [["001", 0, 1]], [["001", 0, 0]], [["001", 0, 0]], []]


def test_undo_and_redo_return_to_the_same_saved_state_and_a_new_change_clears_redo(tmp_path):
    got = run(tmp_path, "isCut wt norm badText setText setCut toggleDrop moveTo editNow change swap undo snapshot dirty", """
const states = [snapshot()], step = f => { f(); states.push(snapshot()); };
step(() => setCut('001', [1, 2], true)); step(() => setText('001', 0, 'Boa')); step(() => toggleDrop('002')); step(() => moveTo('003', 0));
S.saved = snapshot();
const back = states.slice(0, -1).reverse().every(s => { undo(); return snapshot() === s; }); undo();
out([back, S.undo.length, S.redo.length, dirty()]);
const again = states.slice(1).every(s => { redo(); return snapshot() === s; }); redo();
out([again, S.undo.length, S.redo.length, dirty(), said]);
undo(); setCut('003', [0], true); out([S.redo.length]); const s = snapshot(); redo(); out(snapshot() === s);""")
    assert got == [[True, 0, 4, True], [True, 4, 0, False, "Redone"], [0], True]


def test_find_and_redo_have_a_button_and_the_find_field_keeps_the_shortcuts_out():
    assert 'id="findb" title="Ctrl+F"' in PAGE and 'id="redo"' in PAGE and '<form id="fb" role="search" hidden>' in PAGE
    keys = PAGE.split("fb.addEventListener('keydown'")[1].split("\n});")[0]
    assert "e.stopPropagation();" in keys

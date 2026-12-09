# Grill: local-ai-features

Four features on the local Ollama model (contentorder.MODEL, llama3.2:3b, via contentorder._ollama_ask / llm_unavailable).
All answers below: user accepted the recommendation ("sim", 2026-11-16).

1. **Retakes / production talk mid-clip** — suggest cuts for false starts the speaker repeats and off-topic production talk anywhere in a clip (autocut regex only covers clip edges).
2. **Episode text** — title, short description, topic bullet list.
3. **Vocabulary** — suggest proper names for episode.yaml `vocabulary`.
4. **Over max_duration** — model-suggested passages to cut, offered alongside the existing "Speed up to fit" toggle (edit.max_speedup).

## Questions and answers

- Q1 Where: web UI only (`podcastificator web` editor). No new CLI commands.
- Q2 Retakes run on demand: a "Find retakes" button in the editor, as a background job. autocut regex keeps running at prepare as today.
- Q3 Cut suggestions (retakes and fit-to-length) are proposals only: highlighted lines with accept / accept all; nothing is struck until accepted.
- Q4 Fit-to-length cuts: the model picks whole sentences/lines, least essential first, summing to at least the overage. Shown next to "Speed up to fit" only when the edit is over max_duration; both can be combined (cuts recompute the overage the speed-up then covers).
- Q5 Episode text: a "Generate episode text" button; writes out/<name>-notes.md (title, short description, topic bullets) from the edited (kept) text only; shown in a panel with a copy button, editable by hand. No timestamped chapters.
- Q6 Vocabulary: "Suggest names" button lists proper names found in transcripts with checkboxes; checked ones are appended to episode.yaml `vocabulary`; UI says a re-prepare is needed for Whisper to use them. Re-prepare is not started automatically.
- Q7 Without the local model (ollama down, model not pulled, or declined at first run): buttons shown disabled with the reason (llm_unavailable()), pointing to Settings, like content order does.

## Assumptions

- Model calls go through an injectable `ask` seam like contentorder.llm, so tests never need Ollama (tests/conftest.py no_local_model).
- Model answers are parsed defensively (JSON); an unparseable answer is reported as an error in the job, never applied.
- Long transcripts may exceed what a 3B model handles well: chunk per clip where the task allows (retakes, names); episode text and fit cuts may send the whole kept text.

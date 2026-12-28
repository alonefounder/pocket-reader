# Pocket Reader — Fly.io Hack-mas 2026 submission

**Agent name:** Pocket Reader (Sprite `tg-reader`)

**What it does:** A personal reading agent that lives on a Fly.io Sprite. Give it any URL
and it fetches the page, strips it down to clean readable text, generates a plain-English
TL;DR through a Sprites connector, and files the reading notes into a GitHub "library"
repo so everything you've read stays searchable. Built by a UPSC aspirant who needed to
turn endless web reading into exam-ready notes.

**Sprites connectors used:**
- GitHub connector — reading notes are saved as searchable notes in the owner's library repo
- Custom API connector (LLM gateway) — TL;DR summaries, with an extractive fallback when the model is unavailable

**Links**
- Code: https://github.com/alonefounder/pocket-reader
- Live demo (public URL): https://tg-reader-caqep.sprites.app

Built during Hack-mas (Dec 26 – Jan 1) on Fly's free plan, $1 sprite trial, no card.

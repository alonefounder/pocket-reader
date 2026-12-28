# Pocket Reader

A personal reading agent that lives on a [Fly.io Sprite](https://fly.io/sprites). Built for [Fly.io Hack-mas](https://fly.io/hackmas/).

Send it any URL and it fetches the page, extracts clean readable text, builds a TL;DR, lists the links, and saves reading notes to **GitHub through a Sprites connector** (the token never enters the Sprite, so neither the code it runs nor a prompt that tricks it can leak the key). It keeps a searchable local library too.

- `POST /api/read {url}` → title, TL;DR, full text, links
- `POST /api/save {url, markdown}` → note saved to the `reader-notes` repo via the Sprites GitHub connector, plus a local copy
- `POST /api/search {q}` → search saved notes
- `GET /` → chat UI

Single-file Python 3, standard library only. Register on the Sprite with:

    sprite-env service register http --port 8080 --protocol http -- python3 /app/app.py

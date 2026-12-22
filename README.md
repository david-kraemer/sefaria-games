# Where is it from?

Given a single verse, name its book (all Tanakh) or its parasha (Torah only).

    uv run serve.py        # then open http://127.0.0.1:8000

The first run downloads the Hebrew from Sefaria into `tanakh.json` and JPS 1985
into `tanakh_en_jps1985.json`. The translation is under copyright (CC-BY-NC), so
leave that file out of anything you publish. Verses can be shown in either
language; a verse is used only if it is unique in both. Guesses are
logged to `guesses.db` per player; names are not passwords, just labels. The Rashi hint needs a network connection.

    uv run --with fastapi --with httpx --with uvicorn --with pytest pytest

## Letting others play

    uv run serve.py --lan  # others open http://<this computer's address>:8000

Use only on a network you trust: traffic is unencrypted and anyone can play
under any name. Records can be cleared only from the host computer.

## Rules

- The whole verse is shown. It occurs in only one book (ignoring vowels,
  vav and yod). I and II Samuel, Kings and Chronicles each count as one book.
- Correct book: 1 point, less 0.2 per hint. Right chapter: 0.5 more
  (for split books, say which: `II Kings 4`).
- Recent misses are revisited more often.

In parasha mode the verse occurs in only one parasha, and there is no chapter
bonus. Each mode keeps its own record.

## Ideas not yet built

- Whose comment? (Rashi, Rashbam, Ibn Ezra, Ramban, Bekhor Shor)
- Parallel passages: Samuel or Chronicles?
- Onkelos in reverse
- Put shuffled verses in order

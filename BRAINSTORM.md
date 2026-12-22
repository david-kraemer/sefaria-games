# Sefaria Games — Brainstorm

Design goals for this list:
- **Real game loops, not cold-recall flashcards.** Give players deduction, intuition, estimation, speed, or progressive clues instead of binary "know it or guess blind."
- **Accessible across skill levels.** Use Sefaria's link count (`/api/links/{ref}` length) as a built-in fame/difficulty dial so Easy mode draws from heavily-cited classics and Hard mode reaches into deep cuts.
- **Exploit what makes Sefaria unique:** the intertextual link graph, Topics knowledge graph, composition dates/places (`compDate`/`compPlace`), dictionaries (Jastrow/BDB/Klein), multiple translations, commentary webs, manuscripts, and local Tanakh corpus statistics.

---

## Ideas

### 1. The Citation Detective (Reverse-Link Mystery)
- **Core loop:** Hide the target verse completely. Reveal *the texts that quote it* one clue at a time (e.g., an unexpected Gemara citation → a Rashi comment with the verse words blanked out → where it appears in the Siddur → a Midrash). Guess the verse, story, or topic from its cultural ripple effects.
- **Sefaria data:** `/api/links/{ref}` filtered by category (`Talmud`, `Commentary`, `Liturgy`, `Midrash`).
- **Why it works:** Progressive deduction; rewards broad cultural literacy and lateral thinking instead of verbatim memorization.

### 2. Six Degrees of Sefaria (WikiGame)
- **Core loop:** Start at one text (e.g., *Genesis 1:1* or *Pirkei Avot 1:1*) and click through Sefaria's live link graph to reach a target text (e.g., *Shulchan Arukh, Orach Chayim 670*) in the fewest hops. Great as a daily shared puzzle with a fixed start/end pair.
- **Sefaria data:** `/api/links/{ref}` + `/api/v3/texts/{ref}`.
- **Why it works:** Turns the Talmudic/commentary web into a navigable maze; produces genuinely funny paths and instant replayability.

### 3. Click the Trigger Word (Close-Reading Puzzle)
- **Core loop:** Show a verse alongside a short Rashi, Ibn Ezra, Ramban, or Rashbam comment (with the opening quote / *dibbur hamatchil* stripped). Instead of naming the book, click **which exact word or phrase in the verse** bothered the commentator.
- **Sefaria data:** Verse text + linked commentaries (`/api/links/{ref}` where `type == "commentary"`).
- **Why it works:** Zero trivia barrier, tactile UI, and teaches real close reading.

### 4. Hot-or-Cold Tanakh (Scroll/Timeline Deduction)
- **Core loop:** An upgrade to the classic "where is this verse from?" game in the spirit of *Wordle*/*Globle*. Every guess lands on a visual Tanakh timeline and tells you direction and distance (e.g., *"4 books later, same division — Nevi'im"* or chapter proximity).
- **Sefaria data:** Local `tanakh.json` + book/chapter ordering.
- **Why it works:** Replaces a brick wall with a narrowing deduction loop.

### 5. Higher / Lower: Most Quoted in Jewish History
- **Core loop:** Pit two famous verses (or two topics, or two rabbis) head-to-head: *which one has more links across the Sefaria library?* Build a streak, and let players inspect the weirdest citations after each round.
- **Sefaria data:** Link counts from `/api/links/{ref}` (pre-indexed for speed) or topic link counts from `/api/v2/topics/{slug}`.
- **Why it works:** Instant 50/50 entry point, zero intimidation, genuinely surprising rankings.

### 6. Sefaria Chronoguessr (Time & Place)
- **Core loop:** Show a short translated excerpt from a commentary, halakhic code, midrash, philosophical work, or Chassidic text (title and author hidden). Drop a pin on a world map and set a century slider. Score like *GeoGuessr*.
- **Sefaria data:** `/api/v2/index/{title}` (`compDate`, `compPlace`) + text excerpts.
- **Why it works:** Rewards historical and stylistic intuition ("sounds like 12th-century Spain" vs. "19th-century Eastern Europe") rather than memorizing exact citations.

### 7. Hillel or Shammai? / Who Won the Halakha?
- **Core loop:** Present a real Mishnah/Gemara dispute (the scenario and both rulings). Players guess either *which side is Beit Hillel vs. Beit Shammai* (or *Rashi vs. Ibn Ezra*) or *which opinion became normative halakha*.
- **Sefaria data:** Curated/parsed Mishnah & Talmud dispute passages + Shulchan Arukh / Rambam links.
- **Why it works:** 50/50 barrier to entry, sparks debate if played socially, and highlights actual legal reasoning.

### 8. Jastrow Balderdash (Dictionary Bluff)
- **Core loop:** Display a real Talmudic Aramaic or rare Biblical Hebrew word with 4 real dictionary definitions—1 true, 3 pulled from other real entries. Pick the real definition.
- **Sefaria data:** `/api/words/{word}` (Jastrow, BDB, Klein lexicons).
- **Why it works:** Effortless to play, often hilarious (Jastrow definitions can be delightfully specific), and secretly teaches vocabulary.

### 9. Sefaria Connections (4×4 Grid)
- **Core loop:** *NYT Connections* built from Jewish texts: 16 tiles (verses, people, tractates, or Hebrew words) concealing 4 hidden groups (e.g., *"People who hid in a cave"*, *"Tractates with no Gemara"*, *"Words appearing only once in Bereishit"*).
- **Sefaria data:** Topics API (`/api/topics`), catalog metadata, and `tanakh.json` word stats (semi-automated candidate generation + light curation).
- **Why it works:** Beloved daily puzzle format; blends clever wordplay with Jewish literacy.

### 10. Timeline Builder (*Wikitrivia* Style)
- **Core loop:** A more playable cousin of "put shuffled verses in order." Start with 1 anchor verse/event on a timeline. Each turn deals 1 new famous verse/event; place it before, between, or after the existing cards. Survive as long as possible as the gaps get tighter.
- **Sefaria data:** High-link-count verses from `tanakh.json` (or historical works ordered by `compDate`).
- **Why it works:** Starts super easy and ramps smoothly in tension as the timeline fills up.

### 11. Pasuk Dominoes / Word Chain
- **Core loop:** Chain verses where the last word (or shoresh) of one verse matches the first word of the next—either as a solo puzzle (*connect word A to word B in ≤ 5 verses*) or head-to-head against a bot.
- **Sefaria data:** Local `tanakh.json` (fast local indexing by opening/closing word or root).
- **Why it works:** Tactile, constructive wordplay rather than passive quizzing; fast to run completely offline.

### 12. Genre Conveyor Belt (Fast Sorter)
- **Core loop:** Short, punchy translated snippets scroll in and you rapidly sort them into 2–3 buckets (*Psalms vs. Proverbs vs. Kohelet*, *Mishnah vs. Midrash vs. Zohar*, or *Rashi vs. Rambam vs. Rebbe Nachman*). A timer and streak multiplier give it an arcade feel.
- **Sefaria data:** Text samples from distinct corpus categories/authors.
- **Why it works:** Turns stylistic recognition ("vibes") into a high-energy, low-stress arcade loop.

### 13. Word Heatmap (Guess the Word from Its Tanakh Footprint)
- **Core loop:** Plot a bar chart showing how often a mystery Hebrew or English word appears across all 39 books of Tanakh (e.g., huge spikes in Leviticus/Numbers and zero in Esther; or spikes in Genesis and Ruth). Players guess the word, with optional hints revealing a top example verse with the word blanked out.
- **Sefaria data:** Local `tanakh.json` / `tanakh_en_jps1985.json` (instant word-frequency indexing, zero API latency).
- **Why it works:** Visual, data-driven, and genuinely original—rewards structural intuition about Tanakh rather than verbatim recall.

### 14. Tanakh Redactle (Blackout Story)
- **Core loop:** Take a famous chapter or narrative (*Akedah*, *Tower of Babel*, *David & Goliath*, *Oven of Akhnai*) and black out every content word. Players type words (English or Hebrew) to uncover every matching occurrence across the passage until they name the story or chapter.
- **Sefaria data:** Curated high-link-count chapters/sugyot via `/api/v3/texts/{ref}` or local `tanakh.json`.
- **Why it works:** Pure deductive flow—anyone can start probing with common words (`king`, `water`, `fire`, `son`) and watch the scene materialize.

### 15. Manuscript Detective (Read the Scroll)
- **Core loop:** Show a cropped line from a real medieval manuscript scan and challenge players to match it to one of 4 printed verses (or transcribe a single target word).
- **Sefaria data:** Sefaria Manuscripts API (`/api/manuscripts/{ref}` — Leningrad Codex, Aleppo Codex, Munich 95 Talmud, Cairo Geniza).
- **Why it works:** Tactile, visual, and uniquely enabled by Sefaria's archival holdings.

### 16. Lost in Translation (Spot the Imposter / Match the Translator)
- **Core loop:** Two modes using Sefaria's multi-translation corpus: (a) show 3 English translations of the same verse + 1 imposter from a different verse and spot the odd one out, or (b) show 4 renderings of one famous verse and match each to its translator (e.g., JPS 1917 vs. Robert Alter vs. Everett Fox vs. Targum Onkelos in English).
- **Sefaria data:** Multiple text versions per ref via `/api/v3/texts/{ref}?version=all`.
- **Why it works:** Playful close reading that highlights how wildly translation choices reshape meaning.

### 17. Who's Talking? (Progressive Voice Reveal)
- **Core loop:** Extract direct-speech quotes from Tanakh or named rabbis in Mishnah/Talmud/Pirkei Avot. Reveal one quote at a time from a mystery speaker (from subtle to iconic—e.g., Pharaoh, Balaam, Abigail, Job, Rabbi Akiva) until the player names who is speaking.
- **Sefaria data:** Dialogue-extracted verses from `tanakh.json` / translations, or named statements via Topics/Talmud text.
- **Why it works:** Progressive clues let players converge on a character by personality, tone, and context.

### 18. Why Is This the Haftarah?
- **Core loop:** Pair a Torah Parasha with its Haftarah (or 4 candidate Haftarot) and challenge players to identify either which Haftarah belongs or *what the hidden link is* (a shared rare word, parallel plot beat, recurring figure, or seasonal occasion).
- **Sefaria data:** `/api/calendars` + Sefaria Parasha/Haftarah index and shared-link/word overlap.
- **Why it works:** Uncovers one of the coolest built-in hypertext traditions in Jewish liturgy.

### 19. Topic Bridge (Two-Concept Linker)
- **Core loop:** Present two seemingly unrelated Jewish concepts (e.g., *"Salt"* and *"Passover"*, or *"Bees"* and *"Prophecy"*). Players pick or deduce the bridge verse/passage that connects both concepts.
- **Sefaria data:** Topics API (`/api/v2/topics/{slug}`) intersection queries across linked texts.
- **Why it works:** Celebrates unexpected Midrashic and Talmudic associations in a quick, surprising puzzle.

### 20. Sefaria Contexto (Semantic Hot-or-Cold)
- **Core loop:** Pick a secret Jewish concept, figure, or famous verse. Players guess any word or phrase and receive a semantic proximity rank (`#3,410 → #185 → #14 → #1`), homing in purely by meaning and conceptual neighborhood.
- **Sefaria data:** Semantic search / embeddings over Sefaria topics & high-link-count texts.
- **Why it works:** Zero citation knowledge required—pure associative exploration.

---

## Already Noted in `README.md` (not counted above)
- Whose comment? (Rashi, Rashbam, Ibn Ezra, Ramban, Bekhor Shor)
- Parallel passages: Samuel or Chronicles?
- Onkelos in reverse
- Put shuffled verses in order

"""The content back office. Start it with tools/office.sh.

Pages read the committed database, the sources lock and git; anything that
changes the content runs a pipeline script, so the command line and this page
follow the same rules (docs/01_philosophy.md).
"""

import re
import time

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for
from markupsafe import Markup, escape

from office import browse, catalog, jmdict, jobs, schema_graph, state, versions
from office.docs import table_docs

# pipeline/ modules, on the path once office.state is imported.
import overrides  # noqa: E402
import curriculum_log  # noqa: E402
import proposals  # noqa: E402
import sources as source_registry  # noqa: E402
import upstream  # noqa: E402

app = Flask(__name__)
# Page edits show on reload, without restarting the office.
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.add_extension("jinja2.ext.do")
jmdict.start()

# Which syncs read each source, in pipeline order. An upgrade runs them, then
# the diff report.
FAMILIES: dict[str, tuple[str, list[str]]] = {
    "jmdict": ("JMdict", ["sync_vocabulary", "sync_sentences"]),
    "kanjidic2": ("KANJIDIC2", ["sync_kanji", "sync_vocabulary"]),
    "kanji_data": ("kanji-data", ["sync_kanji"]),
    "kanjivg": ("KanjiVG", ["sync_kanji"]),
    "bccwj": ("BCCWJ", ["sync_vocabulary"]),
    "tatoeba": ("Tatoeba", ["sync_sentences"]),
}

# What each source gives, split the way a sync treats it: facts are applied on
# sync (a correction still wins), the curriculum is only suggested and waits
# for a decision. "kind" is which pending suggestions it feeds.
ROLES: dict[str, dict[str, str]] = {
    "jmdict": {"facts": "Meanings, senses and their labels, readings, part of speech",
               "curriculum": "Which words are common enough to teach", "kind": "words"},
    "kanjidic2": {"facts": "Kanji meanings, readings, school grade, newspaper rank", "curriculum": ""},
    "kanji_data": {"facts": "", "curriculum": "Kanji JLPT levels", "kind": "kanji"},
    "kanjivg": {"facts": "Stroke order drawings", "curriculum": ""},
    "bccwj": {"facts": "Each word's difficulty, each group's share of written Japanese",
              "curriculum": "The frequency order word levels are cut on", "kind": "words"},
    "tatoeba": {"facts": "Example sentences, their translations, the words in each; empty example slots are "
                         "filled on their own", "curriculum": ""},
}


@app.before_request
def same_origin_only():
    """Refuse a POST that did not come from these pages, so another site open
    in the same browser cannot start a sync on 127.0.0.1."""
    if request.method == "POST":
        origin = request.headers.get("Origin") or request.headers.get("Referer", "")
        if not origin.startswith(request.host_url.rstrip("/")):
            abort(403)

FURIGANA = re.compile(r"\{([^|}]*)\|([^}]*)\}")


@app.template_filter("ruby")
def ruby(text: str | None) -> Markup:
    """`{漢字|かんじ}` markup as HTML ruby, everything else escaped."""
    if not text:
        return Markup("")
    out: list[str] = []
    last = 0
    for match in FURIGANA.finditer(text):
        out.append(str(escape(text[last:match.start()])))
        out.append(f"<ruby>{escape(match.group(1))}<rt>{escape(match.group(2))}</rt></ruby>")
        last = match.end()
    out.append(str(escape(text[last:])))
    return Markup("".join(out))


KANA_RUN = re.compile(r"[\u3040-\u30ff\u30fc]+")


def _hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in text)


@app.template_filter("furigana")
def furigana(word: str, reading: str | None) -> Markup:
    """A word with its reading as ruby over the kanji only: 食べる over たべる
    gives 食(た)べる. The kana in the word anchor the split; when they do not
    match the reading, the whole word gets the whole reading."""
    if not reading or reading == word or not re.search(r"[^\u3040-\u30ff\u30fc]", word):
        return Markup(escape(word))
    parts: list[tuple[str, bool]] = []  # (text, is kana)
    last = 0
    for match in KANA_RUN.finditer(word):
        if match.start() > last:
            parts.append((word[last:match.start()], False))
        parts.append((match.group(), True))
        last = match.end()
    if last < len(word):
        parts.append((word[last:], False))
    pattern = "".join(re.escape(_hiragana(t)) if kana else "(.+?)" for t, kana in parts)
    found = re.fullmatch(pattern, _hiragana(reading))
    if not found:
        return Markup(f"<ruby>{escape(word)}<rt>{escape(reading)}</rt></ruby>")
    readings = iter(found.groups())
    return Markup("".join(
        str(escape(t)) if kana else f"<ruby>{escape(t)}<rt>{escape(next(readings))}</rt></ruby>"
        for t, kana in parts
    ))


@app.template_filter("tag_label")
def tag_label(text: str | None) -> Markup:
    """Comma-separated JMdict codes (vt, adj-pn) as their descriptions, the
    code on hover. Words that are not codes (noun, verb) stay as they are."""
    parts: list[str] = []
    for part in (text or "").split(","):
        part = part.strip()
        described = jmdict.tag(part)
        parts.append(f'<abbr title="JMdict code: {escape(part)}">{escape(described)}</abbr>' if described
                     else str(escape(part)))
    return Markup(", ".join(parts))


@app.template_filter("lesson_text")
def lesson_text(text: str | None) -> Markup:
    """Lesson text: furigana as ruby, **bold** and *italic*."""
    html = str(ruby(text))
    html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
    return Markup(re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<em>\1</em>", html))


@app.template_filter("cell")
def cell(value: object) -> str:
    """A value short enough for a table cell."""
    if value is None:
        return "∅"
    text = str(value)
    return text if len(text) <= 120 else text[:120] + "…"


@app.template_filter("code")
def code(text: str | None) -> Markup:
    """Doc text with its `backticks` shown as code, everything else escaped."""
    parts = re.split(r"`([^`]*)`", text or "")
    return Markup("".join(
        f"<code>{escape(part)}</code>" if i % 2 else str(escape(part)) for i, part in enumerate(parts)
    ))


@app.template_filter("ago")
def ago(timestamp: float) -> str:
    seconds = int(time.time() - timestamp)
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    return f"{seconds // 3600} h ago"


@app.template_filter("svg")
def svg(text: str | None) -> Markup:
    """A KanjiVG drawing, inline. Its XML prolog and DOCTYPE, whose internal
    subset a browser would print as text, are dropped."""
    if not text or "<svg" not in text:
        return Markup("")
    return Markup(text[text.index("<svg"):])


# Locale codes as they appear in the tables: two letters for kanji and
# senses, three for Tatoeba's sentence translations.
LANGUAGES: dict[str, str] = {
    "en": "English", "eng": "English", "fr": "French", "fra": "French", "de": "German", "deu": "German",
    "es": "Spanish", "spa": "Spanish", "pt": "Portuguese", "por": "Portuguese", "it": "Italian",
    "ita": "Italian", "nl": "Dutch", "nld": "Dutch", "hu": "Hungarian", "hun": "Hungarian",
    "ru": "Russian", "rus": "Russian", "sl": "Slovenian", "slv": "Slovenian", "sv": "Swedish", "swe": "Swedish",
}


@app.template_filter("language")
def language(locale: str) -> str:
    return LANGUAGES.get(locale, locale)


@app.context_processor
def helpers() -> dict:
    return {"link_for": browse.link_for, "running_job": jobs.running()}


# The Browse page each table is best read on. A table not here has none yet,
# and opens raw.
BROWSE_FOR: dict[str, tuple[str, str]] = {
    "kanas": ("browse_kana", "Kana"),
    "kanjis": ("browse_kanji", "Kanji"), "kanji_translations": ("browse_kanji", "Kanji"),
    "vocabulary_entries": ("browse_vocabulary", "Vocabulary"), "vocabulary_senses": ("browse_vocabulary", "Vocabulary"),
    "vocabulary_kanji": ("browse_vocabulary", "Vocabulary"), "coverage_groups": ("browse_vocabulary", "Vocabulary"),
    "grammar_lessons": ("browse_grammar", "Grammar"), "grammar_exercises": ("browse_grammar", "Grammar"),
    "sense_labels": ("sense_labels", "Labels"),
    "sentences": ("browse_sentences", "Sentences"), "sentence_translations": ("browse_sentences", "Sentences"),
    "sentence_words": ("browse_sentences", "Sentences"),
}


@app.get("/")
def overview() -> str:
    with state.connect() as db:
        tables = state.tables(db)
        versions = state.versions(db)
    return render_template(
        "overview.html",
        browse_for=BROWSE_FOR,
        tables=[t for t in tables if not t.user],
        user_tables=[t for t in tables if t.user],
        versions=versions,
        sources=state.sources(),
        check=state.run_check(),
        git=state.git_state(),
    )


@app.get("/tables")
def tables() -> str:
    with state.connect() as db:
        rows = {t.name: t.rows for t in state.tables(db)}
    lanes, learner = schema_graph.lanes(rows, table_docs())
    return render_template("tables.html", lanes=lanes, learner=learner)


@app.get("/schema")
def schema_diagram():
    return redirect(url_for("tables"))


BROWSE_ENDPOINTS: frozenset[str] = frozenset({
    "browse_home", "browse_kana", "browse_kanji", "browse_vocabulary", "browse_vocabulary_group",
    "browse_grammar", "browse_lesson", "browse_tables", "table", "word", "kanji", "sentence", "correction",
    "sense_labels", "kana", "browse_sentences", "browse_sentence_group", "browse_sentence_review",
})


@app.context_processor
def browse_context() -> dict:
    return {"in_browse": request.endpoint in BROWSE_ENDPOINTS}


@app.get("/browse")
def browse_home() -> str:
    with state.connect() as db:
        found = catalog.counts(db)
    return render_template("browse_home.html", counts=found)


@app.get("/browse/kana")
def browse_kana() -> str:
    with state.connect() as db:
        scripts = catalog.kana(db)
    return render_template("browse_kana.html", scripts=scripts)


@app.route("/kana/<character>", methods=["GET", "POST"])
def kana(character: str):
    """One kana: its romaji, place in the chart and twin in the other script.
    Kana are ours (content/characters/kana.json), so Edit changes that file."""
    error = ""
    if request.method == "POST":
        try:
            changed = state.save_kana_romaji({character: request.form.get("romaji", "")})
        except ValueError as problem:
            error = str(problem).capitalize() + "."
        else:
            if not changed:
                return redirect(url_for("kana", character=character))
            return _start(f"Load the romaji of {character}", [jobs.python("pipeline/load_authored.py"),
                                                              jobs.python("tools/diff.py")])
    with state.connect() as db:
        found = catalog.kana_one(db, character)
    if found is None:
        abort(404)
    return render_template("kana.html", error=error, editing="edit" in request.args or bool(error),
                           form=request.form, **found)


@app.get("/browse/kanji")
@app.get("/browse/kanji/<level>")
def browse_kanji(level: str = "N5") -> str:
    if level not in catalog.JLPT:
        abort(404)
    with state.connect() as db:
        groups = catalog.kanji_level(db, level)
        levels = catalog.kanji_levels(db)
    return render_template("browse_kanji.html", level=level, groups=groups, levels=levels)


@app.get("/browse/vocabulary")
@app.get("/browse/vocabulary/<int:level>")
def browse_vocabulary(level: int = 1) -> str:
    with state.connect() as db:
        levels = catalog.vocabulary_levels(db)
        if level not in levels:
            abort(404)
        groups = catalog.vocabulary_groups(db, level)
    return render_template("browse_vocabulary.html", level=level, levels=levels, groups=groups)


@app.get("/browse/vocabulary/<int:level>/<int:group>")
def browse_vocabulary_group(level: int, group: int) -> str:
    with state.connect() as db:
        words = catalog.vocabulary_group(db, level, group)
        groups = catalog.vocabulary_groups(db, level)
    if not words:
        abort(404)
    info = next((g for g in groups if g["index"] == group), None)
    return render_template("browse_group.html", level=level, group=group, words=words, info=info,
                           last=groups[-1]["index"] if groups else group)


def corrected_sentences() -> set[int]:
    return {int(e["tatoeba_id"]) for e in state.all_overrides()["sentences"]}


@app.get("/browse/sentences")
@app.get("/browse/sentences/<int:level>")
def browse_sentences(level: int = 1) -> str:
    corrected = corrected_sentences()
    with state.connect() as db:
        levels = catalog.sentence_levels(db)
        if level not in levels:
            abort(404)
        groups = catalog.sentence_groups(db, level)
        reviews = {name: (title, len(catalog.sentence_filter_ids(db, name, corrected)))
                   for name, (title, _) in catalog.SENTENCE_FILTERS.items()}
    return render_template("browse_sentences.html", level=level, levels=levels, groups=groups, reviews=reviews)


@app.get("/browse/sentences/<int:level>/<int:group>")
def browse_sentence_group(level: int, group: int) -> str:
    with state.connect() as db:
        words = catalog.sentence_group(db, level, group, corrected_sentences())
        last = db.execute("SELECT max(group_index) FROM vocabulary_entries WHERE vocabulary_level = ?",
                          (level,)).fetchone()[0]
    if not words:
        abort(404)
    return render_template("browse_sentence_group.html", level=level, group=group, words=words, last=last)


# A review list shows this many sentences at most; the count says how many match.
REVIEW_LIMIT = 300


@app.get("/browse/sentences/review/<name>")
def browse_sentence_review(name: str) -> str:
    if name not in catalog.SENTENCE_FILTERS:
        abort(404)
    corrected = corrected_sentences()
    with state.connect() as db:
        ids = catalog.sentence_filter_ids(db, name, corrected)
        rows = catalog.sentence_rows(db, ids[:REVIEW_LIMIT], corrected)
    return render_template("browse_sentence_review.html", name=name, title=catalog.SENTENCE_FILTERS[name][0],
                           total=len(ids), rows=rows, limit=REVIEW_LIMIT)


@app.get("/browse/grammar")
@app.get("/browse/grammar/<level>")
def browse_grammar(level: str = "basics") -> str:
    with state.connect() as db:
        levels = catalog.grammar_level_counts(db)
        if level not in levels:
            abort(404)
        themes = catalog.grammar_level(db, level)
    return render_template("browse_grammar.html", level=level, levels=levels, themes=themes,
                           names=dict(catalog.GRAMMAR_LEVELS))


@app.get("/browse/lesson/<path:path>")
def browse_lesson(path: str) -> str:
    locale = request.args.get("locale", "en")
    with state.connect() as db:
        found = catalog.lesson(db, path, locale)
    if found is None:
        abort(404)
    return render_template("browse_lesson.html", locale=locale, names=dict(catalog.GRAMMAR_LEVELS), **found)


@app.get("/browse/tables")
def browse_tables() -> str:
    with state.connect() as db:
        listed = state.tables(db)
    return render_template("browse.html", tables=listed, docs=table_docs())


@app.get("/browse/tables/<name>")
def table(name: str) -> str:
    with state.connect() as db:
        if name not in browse.table_names(db):
            abort(404)
        page = browse.table_page(
            db, name,
            search=request.args.get("q", "").strip(),
            column=request.args.get("col", ""),
            value=request.args.get("val", ""),
            sort=request.args.get("sort", ""),
            page=request.args.get("page", 1, type=int),
        )
    return render_template("table.html", name=name, page=page, doc=table_docs().get(name), args=request.args)


# Each correctable kind's page: its endpoint, the URL argument holding the
# key, and its template. The page reads its facts, and with ?edit turns them
# into a correction form in place.
DETAIL: dict[str, tuple[str, str, str]] = {
    "kanji": ("kanji", "character", "kanji.html"),
    "vocabulary": ("word", "jmdict_id", "word.html"),
    "sentences": ("sentence", "tatoeba_id", "sentence.html"),
}
LOADERS = {"kanji": browse.kanji, "vocabulary": browse.word, "sentences": browse.sentence}


def _detail(kind: str, key: str, editing: bool = False, form=None, error: str = "") -> str:
    """A word, kanji or sentence page. Editing, it also gets the correctable
    values (from the failed form when there is one)."""
    with state.connect() as db:
        found = LOADERS[kind](db, int(key) if kind == "sentences" else key)
        if found is None:
            abort(404)
        if editing:
            current = overrides.current_values(db, kind, key)
            found |= {"current": current, "values": state.form_values(kind, current, form) if form else current}
    return render_template(DETAIL[kind][2], kind=kind, key=key, editing=editing, error=error,
                           existing=next(iter(state.overrides_for(kind, key)), None),
                           labels=state.sense_labels(), groups=state.LABEL_GROUPS, **found)


@app.get("/words/<jmdict_id>")
def word(jmdict_id: str) -> str:
    return _detail("vocabulary", jmdict_id, "edit" in request.args)


@app.get("/kanji/<character>")
def kanji(character: str) -> str:
    return _detail("kanji", character, "edit" in request.args)


@app.get("/sentences/<int:tatoeba_id>")
def sentence(tatoeba_id: int) -> str:
    return _detail("sentences", str(tatoeba_id), "edit" in request.args)


@app.get("/go/<kind>/<int:row_id>")
def go(kind: str, row_id: int):
    """From a row id, which moves between releases, to the page keyed on the
    stable id."""
    queries = {
        "word": ("SELECT jmdict_id FROM vocabulary_entries WHERE id = ?", "/words/{}"),
        "kanji": ("SELECT character FROM kanjis WHERE id = ?", "/kanji/{}"),
        "sentence": ("SELECT tatoeba_id FROM sentences WHERE id = ?", "/sentences/{}"),
    }
    if kind not in queries:
        abort(404)
    sql, target = queries[kind]
    with state.connect() as db:
        row = db.execute(sql, (row_id,)).fetchone()
    if row is None:
        abort(404)
    return redirect(target.format(row[0]))


@app.get("/search")
def search() -> str:
    q = request.args.get("q", "").strip()
    results = None
    if q:
        with state.connect() as db:
            results = browse.search(db, q)
    return render_template("search.html", q=q, results=results)


@app.get("/sources")
def sources() -> str:
    check = upstream.last()
    paused = source_registry.paused()
    with state.connect() as db:
        found = proposals.status(db)
    waiting = {"words": len(found.pending), "kanji": len(found.kanji)}
    families: list[dict] = []
    for family, (name, syncs) in FAMILIES.items():
        pinned = [src for src in state.sources() if src.key.split("/")[0] == family]
        families.append({
            "id": family, "name": name, "syncs": syncs, "pinned": pinned,
            "paused": paused.get(family), "pausable": source_registry.PAUSABLE.get(family),
            "roles": ROLES[family], "waiting": waiting.get(ROLES[family].get("kind", ""), 0),
            "upstream": [check.results.get(src.key) for src in pinned] if check else [],
            "newer": bool(check) and any(check.results.get(src.key) and check.results[src.key].newer for src in pinned),
        })
    return render_template("sources.html", families=families, check=check, retrieval=upstream.RETRIEVAL,
                           error=request.args.get("error", ""))


@app.post("/sources/<family>/pause")
def source_pause(family: str):
    try:
        source_registry.pause(family, request.form.get("reason", ""))
    except ValueError as problem:
        return redirect(url_for("sources", error=str(problem).capitalize() + "."))
    return redirect(url_for("sources"))


@app.post("/sources/<family>/resume")
def source_resume(family: str):
    source_registry.resume(family)
    return redirect(url_for("sources"))


@app.post("/sources/check")
def sources_check():
    upstream.check()
    return redirect(url_for("sources"))


def _start(title: str, commands: list[list[str]]):
    try:
        job = jobs.start(title, commands)
    except jobs.Busy:
        return redirect(url_for("job", job_id=jobs.running().id))
    return redirect(url_for("job", job_id=job.id))


def _syncs(names: list[str]) -> list[list[str]]:
    return [jobs.python(f"pipeline/{name}.py") for name in names]


@app.post("/sources/<family>/<action>")
def source_action(family: str, action: str):
    if family not in FAMILIES or action not in ("upgrade", "sync"):
        abort(404)
    name, syncs = FAMILIES[family]
    commands = _syncs(syncs) + [jobs.python("tools/diff.py")]
    if action == "upgrade":
        return _start(f"Upgrade and sync {name}", [jobs.python("pipeline/fetch.py", "--upgrade", family)] + commands)
    return _start(f"Sync {name}", commands)


@app.post("/sync-all")
def sync_all():
    return _start("Sync everything", [jobs.python("pipeline/generate.py"), jobs.python("tools/diff.py")])


@app.get("/jobs")
def job_list() -> str:
    return render_template("jobs.html", jobs=jobs.recent())


@app.get("/jobs/<int:job_id>")
def job(job_id: int) -> str:
    found = jobs.get(job_id)
    if found is None:
        abort(404)
    return render_template("job.html", job=found)


@app.get("/jobs/<int:job_id>/log")
def job_log(job_id: int):
    """New lines since `from`, for the job page to poll. The last line is
    always resent, since a progress line is rewritten in place."""
    found = jobs.get(job_id)
    if found is None:
        abort(404)
    start = max(0, min(request.args.get("from", 0, type=int), len(found.lines)) - 1)
    return jsonify(status=found.status, start=start, lines=found.lines[start:], seconds=found.seconds)


@app.get("/curriculum")
def curriculum() -> str:
    find = request.args.get("find", "").strip()
    with state.connect() as db:
        found = proposals.status(db)
        taught: dict[str, tuple[int, int]] = {
            row[0]: (row[1], row[2])
            for row in db.execute("SELECT jmdict_id, vocabulary_level, group_index FROM vocabulary_entries")
        } if find else {}
    results, search_error = jmdict.search(find) if find else ([], "")
    return render_template(
        "curriculum.html", p=found, error=request.args.get("error", "") or search_error,
        find=find, results=results, taught=taught,
        history=curriculum_log.entries()[::-1],
        undoable={e["id"] for e in curriculum_log.undoable().values()},
    )


@app.post("/curriculum/decide")
def curriculum_decide():
    keys = request.form.getlist("key")
    if not keys:
        return redirect(url_for("curriculum", error="Select at least one proposal."))
    if request.form.get("decision") == "reject":
        reason = request.form.get("reason", "").strip()
        if not reason:
            return redirect(url_for("curriculum", error="A rejection needs a reason."))
        state.reject_proposals(keys, reason)
        return redirect(url_for("curriculum"))
    # The tool groups them into commands, each logged with its proposals.
    return _start(f"Accept {len(keys)} curriculum proposal{'s' if len(keys) > 1 else ''}",
                  [jobs.python("tools/curriculum.py", "accept", *keys), jobs.python("tools/diff.py")])


@app.post("/curriculum/unreject")
def curriculum_unreject():
    state.unreject(request.form.get("key", ""))
    return redirect(url_for("curriculum"))


# Old addresses of the levels overview, now Browse → Vocabulary.
@app.get("/curriculum/levels")
def levels():
    return redirect(url_for("browse_vocabulary"))


@app.get("/curriculum/levels/<int:level>/<int:group>")
def group(level: int, group: int):
    return redirect(url_for("browse_vocabulary_group", level=level, group=group))


@app.post("/curriculum/add")
def curriculum_add():
    ids = request.form.getlist("jmdict_id")
    if not ids or not all(i.isdigit() for i in ids):
        return redirect(url_for("curriculum", find=request.form.get("find", ""), error="Select at least one word."))
    level = request.form.get("level", "")
    extra = ["--level", level] if level in ("1", "2", "3", "4", "5") else []
    reason = request.form.get("reason", "").strip()
    if not reason:
        return redirect(url_for("curriculum", find=request.form.get("find", ""), error="Adding a word needs a reason."))
    return _start(f"Add {' '.join(ids)}", [jobs.python("tools/curriculum.py", "add", *ids, *extra, "--reason", reason),
                                          jobs.python("tools/diff.py")])


@app.post("/words/<jmdict_id>/<action>")
def word_action(jmdict_id: str, action: str):
    reason = request.form.get("reason", "").strip()
    if not reason:
        abort(400, "A curriculum change needs a reason.")
    if action == "remove":
        command = jobs.python("tools/curriculum.py", "remove", jmdict_id, "--reason", reason)
    elif action == "move" and request.form.get("level") in ("1", "2", "3", "4", "5"):
        command = jobs.python("tools/curriculum.py", "move", jmdict_id, "--level", request.form["level"],
                              "--reason", reason)
    else:
        abort(400)
    return _start(f"{action.capitalize()} {jmdict_id}", [command, jobs.python("tools/diff.py")])


@app.post("/kanji/<character>/move")
def kanji_move(character: str):
    level = request.form.get("level", "")
    group = request.form.get("group", "")
    reason = request.form.get("reason", "").strip()
    if level not in catalog.JLPT or not reason or (group and not group.isdigit()):
        abort(400, "A move needs a level and a reason.")
    where = ["--group", group] if group else []
    return _start(f"Move {character} to {level}" + (f" group {group}" if group else ""), [
        jobs.python("tools/curriculum.py", "move-kanji", character, "--level", level, *where, "--reason", reason),
        jobs.python("tools/diff.py"),
    ])


@app.post("/curriculum/undo/<int:entry_id>")
def curriculum_undo(entry_id: int):
    return _start(f"Undo curriculum change #{entry_id}", [
        jobs.python("tools/curriculum.py", "undo", str(entry_id), "--reason", "undone from the office"),
        jobs.python("tools/diff.py"),
    ])


@app.post("/curriculum/forget-undone")
def curriculum_forget_undone():
    """Delete one undone line from the log, or all of them; git keeps them."""
    entry_id = request.form.get("id", "")
    curriculum_log.forget_undone(int(entry_id) if entry_id.isdigit() else None)
    return redirect(url_for("curriculum") + "#history")


# The sync that writes a table's source facts back, when its override goes.
OWNING_SYNC: dict[str, str] = {"kanji": "sync_kanji", "vocabulary": "sync_vocabulary", "sentences": "sync_sentences"}


@app.get("/corrections")
def corrections() -> str:
    return render_template("corrections.html", kinds=state.CORRECTABLE, overrides=state.all_overrides())


@app.route("/corrections/<kind>/<key>", methods=["GET", "POST"])
def correction(kind: str, key: str):
    """Corrections are made on the page itself: a GET opens it in edit mode,
    a POST saves, or shows the page again with the problem."""
    if kind not in state.CORRECTABLE:
        abort(404)
    endpoint, argument, _ = DETAIL[kind]
    if request.method == "GET":
        return redirect(url_for(endpoint, **{argument: key}, edit=1))
    with state.connect() as db:
        current = overrides.current_values(db, kind, key)
    if current is None:
        abort(404)
    existing = next(iter(state.overrides_for(kind, key)), None)
    entry = state.correction_entry(kind, key, current, request.form, existing)
    plain = FURIGANA.sub(r"\1", entry.get("furigana", ""))
    if "furigana" in entry and plain != current.get("japanese"):
        error = f"The furigana must spell the sentence: without readings it reads {plain}."
    else:
        try:
            state.save_correction(kind, entry)
        except ValueError as problem:
            error = str(problem).capitalize() + "."
        else:
            return _start(f"Correct {key}", [jobs.python("pipeline/apply_overrides.py"),
                                             jobs.python("tools/diff.py")])
    return _detail(kind, key, editing=True, form=request.form, error=error)


@app.get("/corrections/labels")
def sense_labels_moved():
    return redirect(url_for("sense_labels"))


@app.route("/browse/labels", methods=["GET", "POST"])
def sense_labels():
    error = ""
    if request.method == "POST":
        fields = ["code", "group"] + [f"{locale}_{kind}" for locale in state.LABEL_LOCALES
                                      for kind in ("short", "long")]
        rows = [dict(zip(fields, values)) for values in zip(*(request.form.getlist(f) for f in fields))]
        try:
            state.save_sense_labels(rows)
        except ValueError as problem:
            error = str(problem)
        else:
            return _start("Load the sense labels", [jobs.python("pipeline/load_authored.py"),
                                                    jobs.python("tools/diff.py")])
    with state.connect() as db:
        usage = state.label_usage(db)
    labels = state.sense_labels()
    return render_template("sense_labels.html", labels=labels, usage=usage, groups=state.LABEL_GROUPS,
                           locales=state.LABEL_LOCALES, error=error,
                           unlabelled=sorted(set(usage) - set(labels)))


@app.post("/corrections/<kind>/<key>/delete")
def correction_delete(kind: str, key: str):
    if kind not in state.CORRECTABLE:
        abort(404)
    state.delete_correction(kind, key)
    return _start(f"Delete the correction of {key}",
                  [jobs.python(f"pipeline/{OWNING_SYNC[kind]}.py"), jobs.python("tools/diff.py")])


@app.get("/versions")
def versions_page() -> str:
    found = versions.changes()
    db_changed = any(c.path.startswith("db/") for c in found)
    return render_template(
        "versions.html",
        changes=found,
        report=versions.diff_report() if db_changed else None,
        releases=versions.releases(),
        history=versions.history(),
        repo=versions.repository_url(),
        git=state.git_state(),
        message=request.args.get("message", ""),
        error=request.args.get("error", ""),
        done=request.args.get("done", ""),
    )


@app.post("/versions/commit")
def versions_commit():
    message = request.form.get("message", "").strip()
    if jobs.running():
        return redirect(url_for("versions_page", message=message, error="A job is running; commit when it ends."))
    problem = versions.check_message(message)
    if problem:
        return redirect(url_for("versions_page", message=message, error=problem + "."))
    if not versions.changes():
        return redirect(url_for("versions_page", error="Nothing to commit."))
    ok, output = versions.commit(message)
    if not ok:
        return redirect(url_for("versions_page", message=message, error=output[-300:]))
    return redirect(url_for("versions_page", done=output.splitlines()[0] if output else "Committed."))


@app.post("/versions/revert")
def versions_revert():
    if jobs.running():
        return redirect(url_for("versions_page", error="A job is running; revert when it ends."))
    reverted = versions.revert()
    note = f"Reverted {len(reverted)} file{'s' if len(reverted) != 1 else ''}."
    if any(line.endswith("sources.lock") for line in reverted):
        note += (" sources.lock is back on the old pins, but data/ still holds the newer downloads:"
                 " the next sync will ask you to upgrade or re-fetch them.")
    return redirect(url_for("versions_page", done=note))

"""The content back office. Start it with tools/office.sh.

Pages read the committed database, the sources lock and git; anything that
changes the content runs a pipeline script, so the command line and this page
follow the same rules (docs/01_philosophy.md).
"""

import re

from flask import Flask, abort, redirect, render_template, request
from markupsafe import Markup, escape

from office import browse, state
from office.docs import table_docs

app = Flask(__name__)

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


@app.template_filter("svg")
def svg(text: str | None) -> Markup:
    """A KanjiVG drawing, inline. Its XML prolog and DOCTYPE, whose internal
    subset a browser would print as text, are dropped."""
    if not text or "<svg" not in text:
        return Markup("")
    return Markup(text[text.index("<svg"):])


@app.context_processor
def helpers() -> dict:
    return {"link_for": browse.link_for}


@app.get("/")
def overview() -> str:
    with state.connect() as db:
        tables = state.tables(db)
        versions = state.versions(db)
    return render_template(
        "overview.html",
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
        listed = state.tables(db)
    return render_template("tables.html", tables=listed, docs=table_docs())


@app.get("/tables/<name>")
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


@app.get("/words/<jmdict_id>")
def word(jmdict_id: str) -> str:
    with state.connect() as db:
        found = browse.word(db, jmdict_id)
    if found is None:
        abort(404)
    return render_template("word.html", **found)


@app.get("/kanji/<character>")
def kanji(character: str) -> str:
    with state.connect() as db:
        found = browse.kanji(db, character)
    if found is None:
        abort(404)
    return render_template("kanji.html", **found)


@app.get("/sentences/<int:tatoeba_id>")
def sentence(tatoeba_id: int) -> str:
    with state.connect() as db:
        found = browse.sentence(db, tatoeba_id)
    if found is None:
        abort(404)
    return render_template("sentence.html", tatoeba_id=tatoeba_id, **found)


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

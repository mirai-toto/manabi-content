"""The content back office. Start it with tools/office.sh.

Pages read the committed database, the sources lock and git; anything that
changes the content runs a pipeline script, so the command line and this page
follow the same rules (docs/01_philosophy.md).
"""

from flask import Flask, render_template

from office import state

app = Flask(__name__)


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

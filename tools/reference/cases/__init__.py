"""Case modules of the reference fixture generator (``tools/reference/generate.py``).

``generate.py`` loads every ``*.py`` file in this directory by path (files whose
name starts with ``_`` are skipped). The file name selects the output unit:

- ``<case_id>.py``: a case solved by one engine. Output: ``<out>/<case_id>/``.
- ``<case_id>__<engine>.py``: one engine of a case solved by several engines.
  Output: ``<out>/<case_id>/runs/<engine>/``; ``generate.py`` then rebuilds the
  case summary ``<out>/<case_id>/run.json`` from the sub-runs on disk.

Every module defines::

    CASE_ID: str        # equals the <case_id> part of the file name and deck["case_id"]
    ENGINE: str         # "nec2c" | "emerge" | "openems"; equals the <engine> part if present
    DECK_FILE: str      # file name in benchmarks/decks/, e.g. "01_dipole.json"
    DECK_RUN_ID: str    # optional: the deck run to use when the deck has several for ENGINE

    def run_case(ctx) -> None:
        '''Run the solver and fill ctx.run_dir; finish with ctx.write_run_record(...).'''

``ctx`` is a ``CaseContext`` (see ``generate.py``). ``wire_dipole_halfwave.py`` is
the worked example; ``tools/reference/README.md`` describes the interface, the
solver-script convention and the output layout.

Case modules run in the kernel interpreter and must not import a solver package.
"""

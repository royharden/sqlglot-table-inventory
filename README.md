# SQLGlot table inventory

This command-line utility reads one restricted SQLite SELECT from standard input
and reports the physical table names as compact JSON. It checks the complete
token stream and checks that SQLGlot's parsed statement has the same shape.
It performs syntax-only inspection in memory.

The utility accepts ASCII input up to 2,048 bytes, one SELECT, and at most ten
joins with equality conditions. It supports qualified column names and explicit
aliases. It sorts and deduplicates lowercased table names. Statements outside
the supported grammar return a fixed error and exit status 2.

## Run the example

Use Python 3.10 or later. Install SQLGlot from the exact source revision used by this study.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install 'sqlglot @ git+https://github.com/tobymao/sqlglot.git@9ae1a6a7520a5171b612179509555d4a2977a434'
printf '%s\n' 'SELECT a.id FROM alpha AS a JOIN beta AS b ON a.id=b.id' | python -B table_inventory.py --dialect sqlite
```

```json
{"tables":["alpha","beta"]}
```

Run the bundled functional tests with `python -B -m unittest -v test_portfolio`
in an offline test environment. The tests use synthetic SQL strings and require
no service. Use a network-denied environment when reproducing the original
study's test conditions.

## Upstream provenance

The dependency is [SQLGlot at commit 9ae1a6a](https://github.com/tobymao/sqlglot/commit/9ae1a6a7520a5171b612179509555d4a2977a434),
a source snapshot associated with the v30.26.0 changelog. The study uses
SQLGlot's Python tokenizer and parser APIs. The [upstream MIT notice](upstream-notices/sqlglot-MIT.txt)
applies to SQLGlot.

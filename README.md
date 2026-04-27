# scribe

Scan Python files and insert stub docstrings wherever they're missing. Saves you the annoying work of writing the boilerplate — you just fill in the descriptions.

```
$ python scribe.py ./myproject --dry-run

[scribe] found 23 Python file(s) in /Users/asif/myproject
[scribe] myproject/api/routes.py: 4 missing docstring(s)
  routes.py:12 function 'create_user'
    would insert: '"""TODO: describe create_user.\n\n    Args:\n        payload: TODO\n    ..."""'
  routes.py:31 function 'get_user_by_id'
    would insert: '"""TODO: describe get_user_by_id.\n\n    Args:\n        user_id: TODO\n    ..."""'

[scribe] would add 11 docstring(s)
```

Then run without `--dry-run` to actually write them:

```
$ python scribe.py ./myproject

[scribe] added 11 docstring(s)
[scribe] done — you'll want to fill in the TODOs
```

## usage

```bash
python scribe.py                        # process current directory
python scribe.py ./src                  # process a specific directory
python scribe.py mymodule.py            # process a single file
python scribe.py . --dry-run            # preview changes
python scribe.py . -v                   # verbose (show all files)
python scribe.py . --exclude tests migrations   # skip directories
```

## what it adds

For functions it generates:

```python
def process_order(order_id, user, notify=False):
    """TODO: describe process_order.

    Args:
        order_id: TODO
        user: TODO
        notify: TODO

    Returns:
        bool: TODO
    """
    ...
```

For classes it adds a simple one-liner stub. One-liner functions (single statement body) are skipped since they usually don't need documentation.

## install

```bash
git clone https://github.com/asifmdo11y/scribe
cd scribe
python scribe.py /path/to/your/project --dry-run
```

No dependencies — uses the standard `ast` module.

## notes

- doesn't touch files that already have docstrings where they belong
- skips `self` and `cls` from the args list
- skips `.venv`, `__pycache__`, `build`, etc. automatically
- doesn't touch one-liner functions
- works on Python 3.10+

---

authored by asif

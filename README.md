# scribe

Generates real docstrings for your Python code using Claude.

Not stubs — scribe reads the actual function body and writes documentation that describes what the code does. Point it at a file or directory and it writes docstrings directly into your source.

```
$ python scribe.py ./src

[scribe] 14 Python file(s) in /Users/asif/myproject/src
  routes.py: 6 missing docstring(s)
  models.py: 4 missing docstring(s)
  utils.py: 3 missing docstring(s)

[scribe] added 13 docstring(s)
```

Before:

```python
def normalize_phone(value, country_code="US"):
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if country_code == "US" and len(digits) == 10:
        return f"+1{digits}"
    return f"+{digits}" if not digits.startswith("+") else digits
```

After:

```python
def normalize_phone(value, country_code="US"):
    """Normalize a phone number string to E.164 format.

    Args:
        value: Raw phone number string, may contain formatting characters.
        country_code: ISO country code used to apply country-specific rules.

    Returns:
        E.164 formatted phone string (e.g. "+14155551234"), or None if input is empty.
    """
    if not value:
        return None
    ...
```

## setup

```bash
git clone https://github.com/asifmdo11y/scribe
cd scribe
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
python scribe.py /path/to/your/project --dry-run
```

## usage

```bash
python scribe.py ./src                         # document all Python files
python scribe.py mymodule.py                   # single file
python scribe.py . --dry-run                   # preview what would be added
python scribe.py . --exclude tests migrations  # skip directories
```

## how it works

1. parses Python files with the `ast` module to find functions and classes missing docstrings
2. batches up to 8 targets per API call to keep costs low
3. sends the actual function source to Claude — not just the signature
4. Claude reads the implementation and writes a description of what it actually does
5. inserts the docstrings directly into the source file, preserving indentation

One-liner functions (single statement body) are skipped — they rarely need documentation.

## requirements

- Python 3.10+
- `ANTHROPIC_API_KEY` environment variable

## notes

Scribe processes files in batches of 8 to balance speed and API cost. A typical 1000-line module with 20 undocumented functions costs a few cents and takes about 30 seconds.

Run with `--dry-run` first to see what would be touched. The insertions are reversible via `git diff` / `git checkout`.

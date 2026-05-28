# Regression Guard

## Audit

```
python scripts/audit_suttas.py
```

Checks every JSON sutta against:

- empty `verse.pali`
- ghost word (term not in pali)
- `pronunciations.length != pali.length`
- first-word `gloss > 500 chars` (parser blob-swallow)
- source `.txt` word definitions missing from JSON (WORD_RE coverage)
- baseline regression (verse/word counts dropping)

## Files

- `tests/sutta_baseline.json` — known-good counts. Regenerate after intentional changes:
  ```
  python -c "import json; out={}
  for f in 'pancasila saranagamana namo vandana ratana sn1.8 sn2.1 sn2.4 sn22.59 sn45.8 sn56.11 mn10'.split():
      d=json.load(open(f'data/sutta/{f}.json',encoding='utf-8'))
      out[f]={'verses':len(d['verses']),'words_total':sum(len(v.get('words',[])) for v in d['verses']),'pali_lines_total':sum(len(v.get('pali',[])) for v in d['verses']),'per_verse_words':[len(v.get('words',[])) for v in d['verses']]}
  json.dump(out,open('tests/sutta_baseline.json','w',encoding='utf-8'),ensure_ascii=False,indent=2)"
  ```

- `tests/known_issues.txt` — accepted pre-existing failures (tech debt). Audit
  blocks only NEW issues. Remove a line here when the underlying data is fixed.

## Pre-commit Hook

`.githooks/pre-commit` auto-runs the audit when any of these change:
- `data/sutta/*`
- `data/source/*`
- `scripts/parse_sutta.py`
- `scripts/audit_suttas.py`
- `tests/sutta_baseline.json`
- `tests/known_issues.txt`

Activate once per clone:
```
git config core.hooksPath .githooks
```

Bypass for a single commit (record reason in message):
```
git commit --no-verify
```

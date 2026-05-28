"""Suttalog5 회귀 방지 audit.

검증 항목:
  1. verse.pali가 비어있는 verse 없음
  2. verse.words의 term이 모두 verse.pali token 안에 존재 (ghost word 0)
  3. verse.pronunciations 길이 == verse.pali 길이
  4. 첫 단어 gloss < 500자 (parser blob-swallow 방지)
  5. source .txt의 `^[A-Za-zĀ-ž][...]+\\s*[:=]` 패턴 단어가 JSON words에 존재
  6. tests/sutta_baseline.json과 비교: 게송 수, 단어 수 감소 시 fail

실행: python scripts/audit_suttas.py
실패 시 exit 1, pre-commit hook에서 commit 차단.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "sutta"
SRC_DIR = ROOT / "data" / "source"
BASELINE = ROOT / "tests" / "sutta_baseline.json"

DIACRIT = {
    "ā": "a", "ī": "i", "ū": "u", "ē": "e", "ō": "o",
    "ṃ": "m", "ṁ": "m", "ṅ": "n", "ñ": "n",
    "ṭ": "t", "ḍ": "d", "ṇ": "n", "ḷ": "l",
}


def norm(s):
    if not s:
        return ""
    s = s.lower()
    for k, v in DIACRIT.items():
        s = s.replace(k, v)
    return s


# Match potential word definitions in source files. Must start with a Pali word
# (Latin letters or known diacritics), followed by " : " or " = ".
SRC_WORD_RE = re.compile(
    r"^([a-zA-ZāīūēōṃṁṅñṭḍṇḷĀĪŪĒŌṂṀṄÑṬḌṆḶ]{2,})\s*[:=]\s+\S"
)


def audit_one(sutta_id):
    issues = []
    json_path = DATA_DIR / f"{sutta_id}.json"
    if not json_path.exists():
        return [f"{sutta_id}: JSON missing"]
    d = json.load(open(json_path, encoding="utf-8"))

    for v in d.get("verses", []):
        n = v.get("n", "?")
        pali = v.get("pali", [])
        prons = v.get("pronunciations", [])
        words = v.get("words", [])

        # 1. pali not empty
        if not pali or all(not p.strip() for p in pali):
            issues.append(f"{sutta_id} v{n}: empty pali")

        # 2. ghost word check
        pali_norm = norm(" ".join(pali))
        for w in words:
            t = norm(w.get("term", ""))
            if t and t not in pali_norm:
                issues.append(f"{sutta_id} v{n}: ghost word '{w['term']}'")

        # 3. pronunciations length matches pali length (only if pronunciations defined)
        if prons and len(prons) != len(pali):
            issues.append(
                f"{sutta_id} v{n}: pronunciations length {len(prons)} != pali length {len(pali)}"
            )

        # 4. first word gloss < 500 chars
        if words:
            g = words[0].get("gloss", "")
            if len(g) > 500:
                issues.append(
                    f"{sutta_id} v{n}: first word gloss {len(g)} chars (blob swallow?)"
                )

    # 5. source vs JSON word coverage
    src_path = SRC_DIR / f"{sutta_id}.txt"
    if src_path.exists():
        src_terms = set()
        for line in src_path.read_text(encoding="utf-8").splitlines():
            m = SRC_WORD_RE.match(line)
            if not m:
                continue
            src_terms.add(norm(m.group(1)))
        json_terms = set()
        for v in d.get("verses", []):
            for w in v.get("words", []):
                json_terms.add(norm(w.get("term", "")))
            # Also accept terms recovered into extra (parser dropped them legitimately)
            for ex in v.get("extra", []):
                m = re.match(r"^([a-zA-ZāīūēōṃṁṅñṭḍṇḷĀĪŪĒŌṂṀṄÑṬḌṆḶ]{2,})\s*[:=]", ex)
                if m:
                    json_terms.add(norm(m.group(1)))
        missing = src_terms - json_terms
        # Filter out trivial source noise (e.g. translator markers handled separately)
        missing = {t for t in missing if len(t) >= 3}
        if missing:
            issues.append(
                f"{sutta_id}: {len(missing)} source word(s) not in JSON: "
                + ", ".join(sorted(missing)[:5])
                + ("..." if len(missing) > 5 else "")
            )

    return issues


def baseline_check():
    if not BASELINE.exists():
        return ["baseline missing — run save_baseline first"]
    base = json.load(open(BASELINE, encoding="utf-8"))
    issues = []
    for sid, b in base.items():
        json_path = DATA_DIR / f"{sid}.json"
        if not json_path.exists():
            issues.append(f"{sid}: JSON missing (baseline expects)")
            continue
        d = json.load(open(json_path, encoding="utf-8"))
        v_now = len(d.get("verses", []))
        w_now = sum(len(v.get("words", [])) for v in d.get("verses", []))
        if v_now < b["verses"]:
            issues.append(
                f"{sid}: verses regressed {b['verses']} → {v_now}"
            )
        if w_now < b["words_total"]:
            issues.append(
                f"{sid}: words regressed {b['words_total']} → {w_now}"
            )
    return issues


def load_known_issues():
    """Snapshot of pre-existing audit failures that are tracked technical
    debt, not new regressions. Fix the data over time and remove lines from
    tests/known_issues.txt. Pre-commit only blocks if NEW issues appear."""
    p = ROOT / "tests" / "known_issues.txt"
    if not p.exists():
        return set()
    out = set()
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("- "):
            s = s[2:].strip()
        if s:
            out.add(s)
    return out


def main():
    all_issues = []
    suttas = [p.stem for p in DATA_DIR.glob("*.json") if p.stem != "sn1.8-metta"]
    for sid in suttas:
        all_issues.extend(audit_one(sid))
    all_issues.extend(baseline_check())

    known = load_known_issues()
    new_issues = [i for i in all_issues if i not in known]
    fixed = known - set(all_issues)

    if new_issues:
        print(f"AUDIT FAILED: {len(new_issues)} NEW issue(s)")
        for i in new_issues:
            print("  -", i)
        if known:
            print(f"\n({len(known - set(new_issues))} pre-existing issues tracked in tests/known_issues.txt)")
        sys.exit(1)

    print(f"AUDIT OK: {len(suttas)} suttas validated")
    if known:
        print(f"  {len(known)} pre-existing issues tracked (technical debt)")
    if fixed:
        print(f"  {len(fixed)} previously-known issue(s) now fixed — update tests/known_issues.txt:")
        for f in sorted(fixed)[:5]:
            print(f"    - {f}")


if __name__ == "__main__":
    main()

"""평문 자애경 텍스트를 게송별 JSON으로 파싱.

자애경 라인 패턴:
  1. 타이틀 (1줄)
  2. 배경/서지 ("(한)" 시작, 들여쓰기로 구분)
  3. 게송 시작: ^\d+\.  (빠알리 원문)
  4. 빠알리 후속 줄 (번역자 만나기 전까지)
  5. 번역: ^\((초기불전연구원|한국빠알리성전협회|아짜리야 붓다락키따 스님|냐나몰리 스님|담마간다 스님)\)
  6. 출처: 번역 직후 들여쓰기 시작
  7. 단어: ^<단어>\s*[:=]
  8. 주석: ^\[주석
  9. 메모: ^#
"""
import json
import re
import sys
from pathlib import Path

TRANSLATORS = [
    "초기불전연구원",
    "한국빠알리성전협회",
    "아짜리야 붓다락키따 스님",
    "냐나몰리 스님",
    "담마간다 스님",
]
TRANSLATOR_ABBR = {
    "초": "초기불전연구원",
    "한": "한국빠알리성전협회",
    "아": "아짜리야 붓다락키따 스님",
    "냐": "냐나몰리 스님",
    "담": "담마간다 스님",
}
TR_RE = re.compile(r"^\(([^)]+)\)\s*(.*)")
VERSE_RE = re.compile(r"^\s*(\d+)\.\s*(.*)")
WORD_RE = re.compile(r"^([a-zA-ZāīūēōṃṁṅñṭḍṇḷĀĪŪĒŌṂṀṄÑṬḌṆḶà-ſ]+)\s*[:=]\s*(.*)")


def is_indented(line):
    return line.startswith(" ")


def is_pali_continuation(line):
    """게송 첫 줄 다음의 빠알리 원문 후속 줄 (번역자 prefix 없고, 단어 분해도 아님)."""
    if not line.strip():
        return False
    if TR_RE.match(line):
        return False
    if VERSE_RE.match(line):
        return False
    if WORD_RE.match(line):
        return False
    # Reject only annotation blocks like "[주석" — generic brackets like
    # "[6차 결집본]" prefix legit Pali lines, so don't blanket-reject "[".
    lstr = line.lstrip()
    if lstr.startswith("[주석") or lstr.startswith("[주석:"):
        return False
    if line.lstrip().startswith("#"):
        return False
    if line.startswith("(번역)"):
        return False
    stripped = line.lstrip().lstrip('"“‘').lstrip()
    pali_chars = sum(1 for c in stripped if (c.isascii() and c.isalpha()) or c in "āīūēōṃṁṅñṭḍṇḷ")
    korean_chars = sum(1 for c in stripped if 0xAC00 <= ord(c) <= 0xD7A3)
    return pali_chars > 3 and pali_chars > korean_chars


DIACRIT = str.maketrans({
    "ā": "a", "ī": "i", "ū": "u", "ē": "e", "ō": "o",
    "ṃ": "m", "ṁ": "m", "ṅ": "n", "ñ": "n",
    "ṭ": "t", "ḍ": "d", "ṇ": "n", "ḷ": "l",
})


def normalize_pali(s):
    return s.lower().translate(DIACRIT)


def reorder_verse_words(verse):
    """Drop words whose normalized term is NOT a substring of the verse's
    Pali tokens. Such entries are reference/glossary spillover from the
    source and would otherwise generate ghost word-cards that don't match
    the actual verse text. Their gloss/extras are folded into verse.extra
    so the information stays accessible but no longer drives card UI."""
    pali_norm = normalize_pali(" ".join(verse.get("pali") or []))
    in_pali = []
    dropped = []
    for w in verse.get("words") or []:
        t = normalize_pali(w["term"])
        if t and t in pali_norm:
            in_pali.append(w)
        else:
            dropped.append(w)
    verse["words"] = in_pali
    if dropped:
        bucket = verse.setdefault("extra", [])
        for w in dropped:
            line = f"{w['term']} : {w.get('gloss','')}".strip(" :")
            bucket.append(line)
            for ex in w.get("extras") or []:
                bucket.append(ex)


def parse_sutta(text, sutta_id="sn1.8"):
    lines = text.split("\n")
    result = {
        "id": sutta_id,
        "title": {},
        "background": "",
        "verses": [],
    }

    # 헤더: 라인 1 = 타이틀, 라인 2 = 배경
    if lines:
        title_line = lines[0]
        m = re.match(r"^(.+?)\s*\(([^,)]+)(?:,\s*(.+?))?\)\s*$", title_line)
        if m:
            result["title"] = {
                "ko": m.group(1).strip(),
                "pali": m.group(2).strip(),
                "ref": (m.group(3) or "").strip(),
            }
        else:
            result["title"] = {"ko": title_line.strip()}

    if len(lines) > 1:
        result["background"] = lines[1].strip()

    def looks_like_pali(s):
        if not s: return False
        s = s.strip()
        if not s: return False
        pali_chars = sum(1 for c in s if (c.isascii() and c.isalpha()) or c in "āīūēōṃṁṅñṭḍṇḷ")
        korean_chars = sum(1 for c in s if 0xAC00 <= ord(c) <= 0xD7A3)
        return pali_chars > 5 and pali_chars > korean_chars

    # 게송 anchor 찾기 (Pali 내용 검증)
    anchors = []
    for i, line in enumerate(lines):
        m = VERSE_RE.match(line)
        if not m: continue
        first_pali_candidate = m.group(2)
        # The anchor line should have Pali content OR the next line should
        if looks_like_pali(first_pali_candidate):
            anchors.append((i, m.group(1), first_pali_candidate))
            continue
        # Korean-rich content on the anchor line: section header like
        # "2. 느낌의 관찰" — skip; a real Pali-anchored verse later
        # will register its own anchor.
        kor_chars = sum(1 for c in first_pali_candidate if 0xAC00 <= ord(c) <= 0xD7A3)
        if kor_chars > 0:
            continue
        # Empty (e.g. `261. `) — peek next non-empty line; if Pali, register
        # the anchor with an empty first_pali so parse_verse can collect
        # the Pali from the continuation.
        for j in range(i + 1, min(i + 4, len(lines))):
            nxt = lines[j].strip()
            if not nxt: continue
            if looks_like_pali(nxt):
                anchors.append((i, m.group(1), ""))
            break

    # Fallback: no Pali-anchored verses found. Treat the entire body as
    # a single verse so the sutta still loads.
    if not anchors:
        start = 2 if len(lines) > 2 else 0  # skip title + background
        anchors = [(start, "1", "")]

    for idx, (start, num, first_pali) in enumerate(anchors):
        end = anchors[idx + 1][0] if idx + 1 < len(anchors) else len(lines)
        verse = parse_verse(int(num), lines[start:end], first_pali)
        reorder_verse_words(verse)
        result["verses"].append(verse)

    return result


_KOR_SENTENCE_END_RE = re.compile(r"(다|요|라|네|니|냐|까|군|음|함)[.!?)\s]*$")


def is_korean_pronunciation(line):
    """한글 음역 라인(예: '붓당 사라낭 갓차-미'). 짧고 Pali 음역 패턴.
    한글 평서문(번역 문장) 제외."""
    s = line.strip()
    if not s:
        return False
    if TR_RE.match(s) or VERSE_RE.match(s) or WORD_RE.match(s):
        return False
    if s.startswith("[주석") or s.startswith("#") or s.startswith("(번역)"):
        return False
    kor = sum(1 for c in s if 0xAC00 <= ord(c) <= 0xD7A3)
    pali = sum(1 for c in s if (c.isascii() and c.isalpha()) or c in "āīūēōṃṁṅñṭḍṇḷ")
    if kor < 3 or kor <= pali:
        return False
    # Korean sentence endings ('-다.', '-요.', '-니다', etc.) signal a
    # translation paragraph, not a Pali transliteration.
    if _KOR_SENTENCE_END_RE.search(s):
        return False
    return True


def parse_verse(num, block, first_pali):
    verse = {
        "n": num,
        "pali": [first_pali] if first_pali else [],
        "pronunciations": [None] if first_pali else [],
        "translations": {},
        "translation_sources": {},
        "translation_notes": {},  # 들여쓰기로 분리된 번역 직후 각주
        "words": [],
        "extra": [],  # 메모(#), 주석([주석:..]), 인용 등
    }

    # block[0]은 첫 게송 줄. 다음 줄부터 처리.
    i = 1
    state = "pali"  # pali | translations | words
    current_translator = None
    # If first Pali line has a Korean pronunciation immediately after, capture it
    if first_pali and len(block) > 1 and is_korean_pronunciation(block[1]):
        verse["pronunciations"][-1] = block[1].strip()
        i = 2

    while i < len(block):
        line = block[i]
        stripped = line.strip()

        # 번역자 마커
        m = TR_RE.match(line)
        if m:
            translator, body = m.group(1), m.group(2)
            if translator in TRANSLATOR_ABBR:
                translator = TRANSLATOR_ABBR[translator]
            if translator in TRANSLATORS:
                state = "translations"
                current_translator = translator
                verse["translations"][translator] = body.strip()
                # 다음 줄들이 번역의 multi-line 본문이거나 출처일 수 있음
                i += 1
                continued_lines = []
                while i < len(block):
                    nxt = block[i]
                    if not nxt.strip():
                        i += 1
                        continue
                    if TR_RE.match(nxt) or VERSE_RE.match(nxt):
                        break
                    if WORD_RE.match(nxt) and not is_indented(nxt):
                        break
                    if is_indented(nxt):
                        # 출처
                        verse["translation_sources"][translator] = nxt.strip()
                        i += 1
                        # 다음 줄로 (출처가 1줄로 끝남 보통)
                        continue
                    # 번역 multi-line 후속
                    continued_lines.append(nxt.strip())
                    i += 1
                if continued_lines:
                    verse["translations"][translator] += "\n" + "\n".join(continued_lines)
                continue

        # 빠알리 후속: state==pali일 때 Pali 줄은 append. 비 Pali 줄에서
        # WORD_RE가 발화하면 단어 섹션으로 전환. 그 외(섹션 헤더 등)는 skip.
        if state == "pali":
            if is_pali_continuation(line):
                verse["pali"].append(stripped)
                # peek next line for Korean pronunciation pair
                if i + 1 < len(block) and is_korean_pronunciation(block[i + 1]):
                    verse["pronunciations"].append(block[i + 1].strip())
                    i += 2
                else:
                    verse["pronunciations"].append(None)
                    i += 1
                continue
            if is_korean_pronunciation(line):
                # Orphan pronunciation line (no matching Pali index) — attach to last
                if verse["pali"] and not verse["pronunciations"][-1]:
                    verse["pronunciations"][-1] = stripped
                i += 1
                continue
            if WORD_RE.match(line) and not is_indented(line):
                state = "words"
            else:
                # Untagged Korean translation paragraph between Pali and word
                # definitions — capture as default "한글" translation so the
                # reading page always shows the full-sentence meaning.
                kor = sum(1 for c in stripped if 0xAC00 <= ord(c) <= 0xD7A3)
                lat = sum(1 for c in stripped if c.isascii() and c.isalpha())
                if kor >= 5 and kor > lat and not stripped.startswith("#") \
                        and not stripped.startswith("["):
                    key = "한글"
                    existing = verse["translations"].get(key, "")
                    sep = "\n" if existing else ""
                    verse["translations"][key] = existing + sep + stripped
                i += 1
                continue

        # 단어 분해
        wm = WORD_RE.match(line)
        if wm and state in ("translations", "words"):
            state = "words"
            term, gloss = wm.group(1), wm.group(2)
            entry = {"term": term, "gloss": gloss.strip()}
            # 후속 줄: 들여쓰기, [주석, # 메모, 인용 — 다 다음 단어 만나기 전까지 entry["extra"]에 누적
            extras = []
            i += 1
            while i < len(block):
                nxt = block[i]
                if not nxt.strip():
                    i += 1
                    continue
                if WORD_RE.match(nxt) and not is_indented(nxt):
                    break
                if VERSE_RE.match(nxt):
                    break
                trm = TR_RE.match(nxt)
                if trm:
                    label = trm.group(1).strip()
                    if label in TRANSLATORS or label in TRANSLATOR_ABBR:
                        break
                extras.append(nxt.rstrip())
                i += 1
            if extras:
                entry["extras"] = extras
            verse["words"].append(entry)
            continue

        # 그 외는 extra로
        if stripped:
            verse["extra"].append(stripped)
        i += 1

    return verse


def main():
    args = sys.argv[1:]
    sutta_id = None
    if "--id" in args:
        idx = args.index("--id")
        sutta_id = args[idx + 1]
        args = args[:idx] + args[idx + 2:]
    if len(args) != 2:
        print("usage: parse_sutta.py [--id <id>] <input.txt> <output.json>")
        sys.exit(1)
    src = Path(args[0])
    dst = Path(args[1])
    if not sutta_id:
        sutta_id = src.stem
    text = src.read_text(encoding="utf-8")
    data = parse_sutta(text, sutta_id=sutta_id)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    n_verses = len(data["verses"])
    n_words = sum(len(v["words"]) for v in data["verses"])
    print(f"Wrote {dst}: {n_verses} verses, {n_words} words")


if __name__ == "__main__":
    main()

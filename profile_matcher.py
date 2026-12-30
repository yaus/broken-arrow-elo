"""Local nearest-neighbor ranking for OCR profile candidates."""
from unicodedata import normalize

_GROUP = {c: group for group in ("il|1", "0oо", "5s", "8b", "аa", "еe", "рp", "сc", "хx")
          for c in group}


def key(text):
    return normalize("NFC", text or "").casefold()


def distance(a, b):
    # Four units per edit, one for a common visual substitution.
    if a == b:
        return 0
    if max(len(a), len(b)) > 80:
        return 999
    prev = list(range(0, 4 * (len(b) + 1), 4))
    for i, x in enumerate(a, 1):
        row = [4 * i]
        for j, y in enumerate(b, 1):
            cost = 0 if x == y else 1 if y in _GROUP.get(x, "") else 4
            row.append(min(prev[j] + 4, row[-1] + 4, prev[j-1] + cost))
        prev = row
    return prev[-1]


def rank(rows, level_order, incomplete=False):
    query = key(rows[0].queried_name)
    def score(row):
        return (row.match_type != "exact", level_order[row.level_match],
                distance(query, key(row.matched_name)), row.match_type != "OCR alternative")

    ordered = sorted(rows, key=score)
    best = ordered[0]
    cost = score(best)[2]
    if (incomplete or best.match_type not in ("approximate", "OCR alternative")
            or best.level_match != "match" or not best.player_id or not best.history_evidence
            or best.status not in ("current_elo", "historical_fallback", "rating_unavailable")
            or min(len(query), len(key(best.matched_name))) < 5 or cost > 2
            or any(score(other)[2] < cost + 3 for other in ordered[1:])):
        return ordered
    best.ai_suggested = True
    best.confidence_basis = ("Similar OCR characters, same displayed level and recorded history. "
                             "Verify the suggested profile before using its statistics.")
    best.note += " " + best.confidence_basis
    return ordered

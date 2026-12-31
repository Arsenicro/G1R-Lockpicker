"""
Local Gothic 1 Remake lock database (locks_db.json): load, validate, match, import and save.

One lock:
{
  "id": "old-camp-some-chest",
  "name": "Old Camp, some chest",
  "location": "Old Camp",               # optional
  "gates": 4,                           # 4..7 in the game
  "start_positions": [2, 4, 1, 6],      # hole 1..7 per gate, Gate 1 (bottom) first; 4 is the centre
  "target_positions": [4, 4, 4, 5],     # optional, only when the lock does not open at the centre
  "interactions": {                     # null = not known for that skill
    "Unskilled": [[1, 0, 0, 1], ...],
    "Trained": null,
    "Master": null
  },
  "notes": "...",                       # optional
  "doubt": true                         # optional, other catalogs describe this lock differently
}
Matrix row i = the gate you slide, column j = how gate j reacts: 0 = none, 1 = same direction,
-1 = opposite direction. The diagonal is always 1.

The game removes one link at Trained and two at Master, so a lock with links can not have the same matrix
at two skill levels. A copy of another level's matrix is therefore stored as null (not known).

Also imports Demetri0/gothic-lockpick chests.json entries and unlockmyloot.com '?lock=' codes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid

SKILLS = ("Unskilled", "Trained", "Master")
MIN_GATES, MAX_GATES = 2, 7
HOLES = 7
CENTER = 4
SCHEMA_VERSION = 2

_VALUE_ALIASES = {
    "none": 0, "-": 0, "0": 0, "": 0,
    "same": 1, "s": 1, "mirror": 1, "1": 1, "+1": 1,
    "opposite": -1, "opp": -1, "o": -1, "counter": -1, "-1": -1,
}


class LockValidationError(ValueError):
    pass


def empty_db() -> dict:
    return {"schema_version": SCHEMA_VERSION, "locks": []}


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:40].strip("-") or "lock"


def new_id(name: str) -> str:
    return f"{slugify(name)}-{uuid.uuid4().hex[:6]}"


def _norm_value(v, uses_two_for_opposite: bool) -> int:
    if isinstance(v, str):
        key = v.strip().lower()
        if key not in _VALUE_ALIASES:
            raise LockValidationError(f"Unknown interaction value '{v}'.")
        return _VALUE_ALIASES[key]
    if isinstance(v, bool):
        raise LockValidationError("Interaction values must be numbers, not true/false.")
    v = int(v)
    if v == 2 and uses_two_for_opposite:
        return -1
    if v not in (-1, 0, 1):
        raise LockValidationError(f"Interaction value {v} must be -1, 0 or 1.")
    return v


def normalize_matrix(matrix, gates: int, label: str = "matrix") -> list[list[int]]:
    """Validate an NxN matrix. Also accepts 'same'/'opp' strings and the
    0/1/2 encoding used by the web tool this project is based on."""
    if not isinstance(matrix, list) or len(matrix) != gates:
        raise LockValidationError(f"{label}: expected {gates} rows.")
    flat = [v for row in matrix if isinstance(row, list) for v in row]
    uses_two = any(not isinstance(v, (str, bool)) and int(v) == 2 for v in flat)
    out = []
    for i, row in enumerate(matrix):
        if not isinstance(row, list) or len(row) != gates:
            raise LockValidationError(f"{label}: row {i + 1} must have {gates} values.")
        out.append([1 if i == j else _norm_value(v, uses_two) for j, v in enumerate(row)])
    return out


def _norm_positions(arr, gates: int, label: str) -> list[int]:
    if not isinstance(arr, list) or len(arr) != gates:
        raise LockValidationError(f"{label}: expected {gates} positions.")
    out = []
    for k, p in enumerate(arr):
        try:
            p = int(p)
        except (TypeError, ValueError):
            raise LockValidationError(f"{label}: gate {k + 1} is not a number.") from None
        if not 1 <= p <= HOLES:
            raise LockValidationError(f"{label}: gate {k + 1} must be 1..{HOLES} (got {p}).")
        out.append(p)
    return out


def parse_rules(rules: str, gates: int) -> list[list[int]]:
    """Parse community rule notation 'A:B+,C-;D:E-' (A = plate 1, + = Same,
    - = Opposite; the letter before ':' is the plate you move)."""
    m = [[1 if i == j else 0 for j in range(gates)] for i in range(gates)]
    for part in (rules or "").replace(" ", "").split(";"):
        if not part:
            continue
        src, sep, targets = part.partition(":")
        if not sep or len(src) != 1:
            raise LockValidationError(f"Bad rule '{part}'.")
        i = ord(src.upper()) - 65
        for t in targets.split(","):
            if len(t) != 2 or t[1] not in "+-":
                raise LockValidationError(f"Bad dependency '{t}' in rule '{part}'.")
            j = ord(t[0].upper()) - 65
            if not (0 <= i < gates and 0 <= j < gates) or i == j:
                raise LockValidationError(f"Rule '{part}' refers to a plate outside the lock.")
            m[i][j] = 1 if t[1] == "+" else -1
    return m


def from_community_entry(e: dict) -> dict:
    """Convert a Demetri0/gothic-lockpick chests.json entry to our schema."""
    pos = e.get("pos")
    if not isinstance(pos, list):
        raise LockValidationError("Community entry without 'pos'.")
    names, descs, game = e.get("name") or {}, e.get("desc") or {}, e.get("game") or {}
    name = str(names.get("en") or game.get("name") or "")
    if not any(ch.isalpha() for ch in name):      # some entries are only named "0,1,3,0,0"
        name = "Unnamed lock (" + " ".join("0" if int(p) == 3 else f"{int(p) - 3:+d}" for p in pos) + ")"
    # The same entry must get the same id on every download.
    if game.get("id"):
        lock_id = slugify(re.sub(r"_Lock$", "", str(game["id"])))
    else:
        lock_id = f"{slugify(name)}-{hashlib.md5(str(e.get('id')).encode('utf-8')).hexdigest()[:4]}"
    return {
        "id": lock_id, "name": name, "location": game.get("place") or "", "gates": len(pos),
        "start_positions": [int(p) + 1 for p in pos],
        "interactions": {"Unskilled": parse_rules(e.get("rules", ""), len(pos))},
        "notes": descs.get("en") or "", "doubt": bool(e.get("doubt")),
    }


UML_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def decode_uml_code(code: str) -> dict:
    """Decode an unlockmyloot.com '?lock=' code (or full URL) into a raw lock.
    Format: base64url bit stream -- 3 bits plates-3, 1 display-flip bit,
    3 bits per pin (0-based), 2 bits per link cell (1 = Same, 2 = Opposite)."""
    code = (code or "").strip()
    if "lock=" in code:
        code = code.split("lock=", 1)[1].split("&", 1)[0].split("#", 1)[0]
    if not re.fullmatch(r"[A-Za-z0-9_-]{5,24}", code):
        raise LockValidationError("Not an unlockmyloot lock code.")
    bits = [(UML_ALPHABET.index(ch) >> b) & 1 for ch in code for b in range(5, -1, -1)]
    pos = 0

    def read(width):
        nonlocal pos
        v = 0
        for _ in range(width):
            v = (v << 1) | bits[pos]
            pos += 1
        return v

    n = read(3) + 3
    if len(code) != -(-(4 + 3 * n + 2 * n * (n - 1)) // 6):
        raise LockValidationError("Lock code has the wrong length.")
    read(1)
    pins = [read(3) + 1 for _ in range(n)]
    matrix = [[1 if i == j else 0 for j in range(n)] for i in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                t = read(2)
                if t == 3:
                    raise LockValidationError("Invalid link value in lock code.")
                matrix[i][j] = {0: 0, 1: 1, 2: -1}[t]
    return {"id": f"uml-{code}", "name": f"unlockmyloot {code}", "gates": n,
            "start_positions": pins, "interactions": {"Unskilled": matrix}}


# ---------------------------------------------------------------- one lock
def _is_free(matrix) -> bool:
    """True when every gate moves alone. There is no link to remove, so every skill is the same."""
    return all(v == 0 for i, row in enumerate(matrix) for j, v in enumerate(row) if i != j)


def copied_from(interactions: dict, skill: str) -> str | None:
    """The lower skill whose matrix `skill` merely repeats, which can not be right (see module docs)."""
    m = interactions.get(skill)
    if m is None or _is_free(m):
        return None
    return next((s for s in SKILLS[:SKILLS.index(skill)] if interactions.get(s) == m), None)


def validate_lock(raw: dict) -> dict:
    """Return a normalized copy of `raw` or raise LockValidationError. Unknown fields are dropped."""
    if not isinstance(raw, dict):
        raise LockValidationError("Each lock must be a JSON object.")
    if "pos" in raw and "rules" in raw and "start_positions" not in raw:
        raw = from_community_entry(raw)
    name = str(raw.get("name") or "").strip() or "Unnamed lock"
    start = raw.get("start_positions", raw.get("start"))
    if not isinstance(start, list):
        raise LockValidationError(f"'{name}': missing start_positions.")
    gates = int(raw.get("gates") or len(start))
    if not MIN_GATES <= gates <= MAX_GATES:
        raise LockValidationError(f"'{name}': gates must be {MIN_GATES}..{MAX_GATES}.")
    start = _norm_positions(start, gates, f"'{name}' start_positions")
    target = raw.get("target_positions", raw.get("target"))
    if target is not None:
        target = _norm_positions(target, gates, f"'{name}' target_positions")

    # Files from older versions: "interactions_by_skill", and a bare matrix that was used for all skills.
    given = raw.get("interactions", raw.get("matrix"))
    if isinstance(given, list):
        given = {"Unskilled": given}
    given = {**(given or {}), **(raw.get("interactions_by_skill") or {})}
    interactions = dict.fromkeys(SKILLS)
    for key, matrix in given.items():
        skill = next((s for s in SKILLS if s.lower() == str(key).strip().lower()), None)
        if skill is None:
            raise LockValidationError(f"'{name}': unknown skill '{key}' (use {', '.join(SKILLS)}).")
        if matrix is not None:
            interactions[skill] = normalize_matrix(matrix, gates, f"'{name}' {skill}")
    for skill in reversed(SKILLS):
        if copied_from(interactions, skill):
            interactions[skill] = None
    if not any(interactions.values()):
        raise LockValidationError(f"'{name}': needs the links of at least one skill.")

    lock_id = str(raw.get("id") or "").strip()
    lock = {"id": lock_id if lock_id and lock_id.isascii() else new_id(name), "name": name,
            "location": str(raw.get("location") or "").strip(), "gates": gates, "start_positions": start,
            "target_positions": None if target == [CENTER] * gates else target,
            "interactions": interactions, "notes": str(raw.get("notes") or "").strip(),
            "doubt": bool(raw.get("doubt"))}
    for optional in ("location", "target_positions", "notes", "doubt"):
        if not lock[optional]:
            del lock[optional]
    return lock


def effective_target(lock: dict) -> list[int]:
    return lock.get("target_positions") or [CENTER] * lock["gates"]


def matrix_for_skill(lock: dict, skill: str) -> list[list[int]] | None:
    """The links for this skill, or None when they are not known."""
    m = lock["interactions"].get(skill)
    if m is None:
        for lower in SKILLS[:SKILLS.index(skill)]:
            known = lock["interactions"].get(lower)
            if known is not None and _is_free(known):
                return known
    return m


def available_skills(lock: dict) -> list[str]:
    return [s for s in SKILLS if matrix_for_skill(lock, s) is not None]


def describe(lock: dict) -> str:
    parts = [("⚠ " if lock.get("doubt") else "") + lock["name"]]
    if lock.get("location") and lock["location"].lower() not in lock["name"].lower():
        parts.append(lock["location"])
    return " | ".join(parts)


# ---------------------------------------------------------------- searching by pins
def find_matches(db: dict, gates: int, start: list[int], target: list[int] | None = None) -> list[dict]:
    out = [l for l in db["locks"] if l["gates"] == gates and l["start_positions"] == list(start)
           and (target is None or effective_target(l) == list(target))]
    out.sort(key=lambda l: (bool(l.get("doubt")), -len(available_skills(l))))
    return out


def find_candidates(db: dict, gates: int, start: list, target: list | None = None) -> list[dict]:
    """Locks that agree with every pin set so far (None = not set yet). Trusted locks first."""
    def fits(have, want):
        return all(w is None or w == h for h, w in zip(have, want))
    out = [l for l in db["locks"] if l["gates"] == gates and fits(l["start_positions"], start)
           and (target is None or fits(effective_target(l), target))]
    out.sort(key=lambda l: (bool(l.get("doubt")), l["name"].lower()))
    return out


# ---------------------------------------------------------------- duplicates and look-alikes
def name_key(name: str) -> str:
    """Names that differ only in case / punctuation / spacing count as the same name."""
    return " ".join(re.sub(r"[^\w+\-#]+", " ", name.casefold()).split())


def same_pins(a: dict, b: dict) -> bool:
    return a["start_positions"] == b["start_positions"] and effective_target(a) == effective_target(b)


def compatible(a: dict, b: dict) -> bool:
    """Same pins, and no skill for which both locks are known but disagree."""
    x, y = a["interactions"], b["interactions"]
    return same_pins(a, b) and all(x[s] == y[s] for s in SKILLS if x[s] and y[s])


def same_lock(a: dict, b: dict) -> bool:
    """Same pins and links. Catalogs do not say at which skill a lock was recorded, so a lock with only
    "Unskilled" links also matches when they equal the other lock's Trained or Master links."""
    if not same_pins(a, b):
        return False
    x, y = ({s: m for s, m in l["interactions"].items() if m} for l in (a, b))
    common = x.keys() & y.keys()
    if common and all(x[s] == y[s] for s in common):
        return True
    return any(list(p) == ["Unskilled"] and p["Unskilled"] in q.values() for p, q in ((x, y), (y, x)))


def fill_unknown(lock: dict, other: dict) -> None:
    """Take over links for skills that `lock` does not know, if the two locks do not contradict."""
    if compatible(lock, other):
        merged = {s: lock["interactions"][s] or other["interactions"][s] for s in SKILLS}
        lock["interactions"] = {s: None if copied_from(merged, s) else merged[s] for s in SKILLS}


def best_name(names: list[str]) -> str:
    """The most descriptive name."""
    def score(name):
        generic = bool(re.match(r"(unnamed|unknown|unlockmyloot)\b", name, re.I))
        about_player = bool(re.search(r"lockpick|master pick|chapter", name, re.I))
        return not generic, not about_player, len(set(name_key(name).split())), len(name)
    return max(names, key=score)


def unique_name(db: dict, name: str) -> str:
    taken = {name_key(l["name"]) for l in db["locks"]}
    out, n = name, 1
    while name_key(out) in taken:
        n += 1
        out = f"{name} #{n}"
    return out


_FILLER = set("a an the of in on at to by near next with and from for is it its s no my our".split())
_NUMBERS = {"first": "1", "1st": "1", "second": "2", "2nd": "2", "third": "3", "3rd": "3", "fourth": "4",
            "4th": "4", "fifth": "5", "5th": "5"}
_PLACE_IN_ROOM = set("left right upper lower top bottom far front back middle center central door chest gate "
                     "grate".split())


def _name_parts(name: str) -> tuple[tuple, frozenset]:
    """(words that tell neighbouring locks apart, all other words). A trailing '#2' is ignored."""
    if name.casefold().startswith("unnamed"):
        return (), frozenset()
    words = re.findall(r"[a-z]+\d*|\d+[a-z]*", re.sub(r"#\d+\s*$", "", name.casefold()))
    words = [_NUMBERS.get(w, w) for w in words if w not in _FILLER]
    exact = tuple(w for w in words if w in _PLACE_IN_ROOM or any(ch.isdigit() for ch in w))
    return exact, frozenset(words) - frozenset(exact)


def find_similar(db: dict) -> dict[str, list[tuple[str, str]]]:
    """Locks that may be the same one stored twice: {id: [(other id, what differs), ...]}."""
    locks = [(l, *_name_parts(l["name"])) for l in db["locks"]]
    out: dict[str, list[tuple[str, str]]] = {}
    for i, (a, exact_a, words_a) in enumerate(locks):
        for b, exact_b, words_b in locks[i + 1:]:
            if same_pins(a, b):
                why = "same pins, different links"
            elif exact_a == exact_b and words_a and len(words_a & words_b) >= 0.8 * len(words_a | words_b):
                why = "similar name, different pins"
            else:
                continue
            out.setdefault(a["id"], []).append((b["id"], why))
            out.setdefault(b["id"], []).append((a["id"], why))
    return out


# ---------------------------------------------------------------- files
def _extract_lock_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("locks"), list):
            return data["locks"]
        if isinstance(data.get("entries"), list):     # Demetri0/gothic-lockpick chests.json
            return data["entries"]
        if "start_positions" in data or "start" in data or "pos" in data:
            return [data]
    raise LockValidationError("JSON must be a lock, a list of locks, {\"locks\": [...]} "
                              "or a gothic-lockpick chests.json.")


def load_db(path: str) -> tuple[dict, list[str]]:
    """Load the DB. Returns (db, warnings). Invalid locks are skipped, not fatal."""
    if not os.path.exists(path):
        return empty_db(), []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    db = empty_db()
    warnings = []
    seen = set()
    for raw in _extract_lock_list(data):
        try:
            lock = validate_lock(raw)
        except (LockValidationError, TypeError, ValueError) as e:
            warnings.append(str(e))
            continue
        if lock["id"] in seen:
            lock["id"] = new_id(lock["name"])
        seen.add(lock["id"])
        db["locks"].append(lock)
    return db, warnings


def save_db(path: str, db: dict) -> None:
    """Atomic write: never leaves a half-written locks_db.json behind."""
    payload = {"schema_version": SCHEMA_VERSION, "locks": db.get("locks", [])}
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".locks_db_", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_pretty_json(payload))
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _pretty_json(payload: dict) -> str:
    """Indented JSON, but each matrix row / position list kept on one line."""
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    return re.sub(r"\[\s+([-\d,\s]+?)\s+\]",
                  lambda m: "[" + ", ".join(x.strip() for x in m.group(1).split(",")) + "]",
                  text) + "\n"


def upsert_lock(db: dict, lock: dict) -> bool:
    """Insert or replace by id. Returns True if it replaced an existing lock."""
    for i, existing in enumerate(db["locks"]):
        if existing["id"] == lock["id"]:
            db["locks"][i] = lock
            return True
    db["locks"].append(lock)
    return False


def delete_lock(db: dict, lock_id: str) -> None:
    db["locks"] = [l for l in db["locks"] if l["id"] != lock_id]


COMMUNITY_DB_URL = "https://raw.githubusercontent.com/Demetri0/gothic-lockpick/main/chests.json"


def fetch_community_db(url: str = COMMUNITY_DB_URL, timeout: float = 20) -> object:
    """Download the community chest database (raises OSError/ValueError)."""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "G1R-Lockpick-Helper"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def import_file(db: dict, path: str) -> tuple[int, int, int, list[str]]:
    with open(path, "r", encoding="utf-8") as f:
        return import_data(db, json.load(f))


def import_data(db: dict, data) -> tuple[int, int, int, list[str]]:
    """Merge parsed JSON into db. Returns (added, updated, already known, errors).
    Community entries never overwrite a stored lock. Other files replace locks with the same id."""
    added = updated = known = 0
    errors: list[str] = []
    fresh: set[str] = set()                                  # ids added by this import
    for raw in _extract_lock_list(data):
        try:
            lock = validate_lock(raw)
        except (LockValidationError, TypeError, ValueError) as e:
            errors.append(str(e))
            continue
        stored = next((l for l in db["locks"] if l["id"] == lock["id"]), None)
        if stored is not None:
            if "rules" in raw or stored == lock:
                known += 1
            else:
                upsert_lock(db, lock)
                updated += 1
            continue
        twin = next((l for l in db["locks"] if same_lock(l, lock)), None)
        if twin is not None:
            before = dict(twin["interactions"])
            fill_unknown(twin, lock)
            if twin["id"] in fresh:
                twin["name"] = best_name([twin["name"], lock["name"]])
                if not lock.get("doubt"):
                    twin.pop("doubt", None)
            if before != twin["interactions"] and twin["id"] not in fresh:
                updated += 1
            else:
                known += 1
            continue
        if "rules" in raw and any(l["id"] not in fresh and same_pins(l, lock) and (
                lock.get("doubt") or name_key(re.sub(r"\s*#\d+$", "", l["name"])) == name_key(lock["name"]))
                for l in db["locks"]):
            known += 1                                       # a disputed version of a lock we already have
            continue
        lock["name"] = unique_name(db, lock["name"])
        db["locks"].append(lock)
        fresh.add(lock["id"])
        added += 1
    return added, updated, known, errors


def export_file(db: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(_pretty_json({"schema_version": SCHEMA_VERSION, "locks": db["locks"]}))

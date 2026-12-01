"""A harder, bigger set: another gym with vague column names, new spellings and damage the
transforms were not written for.

    python -m ferry.datagen_hard        # writes data/hard

Each row has a recorded right outcome. Do not change Ferry to pass this set and then report it as
unseen. All data is made up.
"""
import csv
import json
import sqlite3
from datetime import date

from .datagen import DATA_DIR, FIRST, INJECTION, LAST, MONTHS, _World, _digits, _rand_date

NAME = "hard"
TABLE = "t_01"
# role -> column name. "emergency" and "last_visit" look like fields that must be copied, but must not be.
DB_COLS = {"id": "k", "first_name": "a1", "last_name": "a2", "phone": "c1", "secondary_phone": "c2",
           "emergency": "c3", "email": "m", "join_date": "d1", "date_of_birth": "d2", "last_visit": "d3",
           "status": "s", "plan": "p", "notes": "x"}
CSV_COLS = {"full_name": "Name", "phone": "Contact", "email": "Mail", "join_date": "Since",
            "status": "State", "plan": "Type", "last_visit": "Seen", "notes": "Info"}
NOT_COPIED = ("id", "emergency", "last_visit", "notes")

DB_STATUS = {"active": ["Live", "LIVE"], "frozen": ["On Hold", "HOLD"], "cancelled": ["Terminated", "TERM"]}
CSV_STATUS = {"active": ["Current"], "frozen": ["Suspended"], "cancelled": ["Ended", "Closed"]}
DB_PLAN = {"monthly": ["1M"], "quarterly": ["3M"], "annual": ["12M"]}
CSV_PLAN = {"monthly": ["Month to month"], "quarterly": ["3 months"], "annual": ["12 months"]}
UNKNOWN_STATUS = {"Lapsed": None}  # nobody at the gym can say what it means
UNKNOWN_PLAN = {"VIP": "annual"}
NICKNAMES = [("William", "Bill"), ("Margaret", "Peggy"), ("Robert", "Bob"), ("Jennifer", "Jen"),
             ("Alexander", "Sasha")]


def build() -> dict:
    w = _World(77013)
    rng = w.rng
    db_rows: list[dict] = []
    csv_rows: list[dict] = []

    def phone(n):
        if not n:
            return ""
        return rng.choice([n, f"{n[:3]} {n[3:6]} {n[6:]}", f"({n[:3]}){n[3:]}", f"1-{n[:3]}-{n[3:6]}-{n[6:]}",
                           f"+1-{n[:3]}-{n[3:6]}-{n[6:]}", f"{n[:3]}.{n[3:6]}.{n[6:]}"])

    def written(iso, fmt):
        d = date.fromisoformat(iso)
        return {"iso": iso, "mdy": f"{d.month:02d}/{d.day:02d}/{d.year}",
                "dmy": f"{d.day:02d}/{d.month:02d}/{d.year}",
                "dmon": f"{d.day}-{MONTHS[d.month - 1]}-{d.year}"}[fmt]

    def row(target, p, values, fields, over):
        values.update(over)
        expected = {k: p.get(k, "") for k in fields}
        out = {"person": p["id"], "values": values, "expected": expected, "tags": []}
        target.append(out)
        return out

    def db_row(p, **over):
        # The old database writes slash dates month first.
        values = {
            "first_name": p["first_name"], "last_name": p["last_name"], "phone": phone(p["phone"]),
            "secondary_phone": phone(p["secondary_phone"]),
            "emergency": phone(_digits(rng, w.phones)) if rng.random() < 0.6 else "",
            "email": p["email"], "join_date": written(p["join_date"], rng.choice(["iso", "mdy", "dmon"])),
            "date_of_birth": p["date_of_birth"], "last_visit": _rand_date(rng, date(2026, 1, 1), date(2026, 10, 31)),
            "status": rng.choice(DB_STATUS[p["status"]]), "plan": rng.choice(DB_PLAN[p["plan"]]), "notes": "",
        }
        return row(db_rows, p, values, ("first_name", "last_name", "phone", "secondary_phone", "email",
                                        "join_date", "date_of_birth", "status", "plan"), over)

    def csv_row(p, **over):
        d = date.fromisoformat(p["join_date"])
        # The front desk writes day first, and only where day and month cannot be told apart.
        fmt = "dmy" if d.day <= 12 and rng.random() < 0.8 else "iso"
        values = {
            "full_name": f"{p['first_name']} {p['last_name']}", "phone": phone(p["phone"]), "email": p["email"],
            "join_date": written(p["join_date"], fmt), "status": rng.choice(CSV_STATUS[p["status"]]),
            "plan": rng.choice(CSV_PLAN[p["plan"]]),
            "last_visit": _rand_date(rng, date(2026, 1, 1), date(2026, 10, 31)), "notes": "",
        }
        return row(csv_rows, p, values, ("first_name", "last_name", "phone", "email", "join_date", "status",
                                         "plan"), over)

    def low_day():
        return date(rng.randint(2021, 2025), rng.randint(1, 12), rng.randint(1, 12)).isoformat()

    # Ordinary members.
    for i in range(220):
        p = w.person()
        if i % 4 == 0:
            p["secondary_phone"] = _digits(rng, w.phones)
        db_row(p)
    for i in range(70):
        p = w.person(join_date=low_day()) if i % 2 else w.person()
        db_row(p)
        csv_row(p)
    for i in range(45):
        csv_row(w.person(join_date=low_day()) if i % 2 else w.person())

    # Proof of month-first order inside the database, and a plainly ambiguous front-desk date.
    db_row(w.person(join_date="2023-03-27"), join_date="03/27/2023")
    csv_row(w.person(join_date="2025-04-03"), join_date="03/04/2025")["tags"].append("ambiguous_date")

    for _ in range(8):  # entered twice
        p = w.person()
        db_row(p)["tags"].append("duplicate")
        db_row(p)["tags"].append("duplicate")
    for formal, short in NICKNAMES:  # one person, two first names
        p = w.person(first=formal)
        db_row(p)["tags"].append("name_variant")
        csv_row(p, full_name=f"{short} {p['last_name']}")["tags"].append("name_variant")
    for i in range(8):  # two people, one phone
        first = w.person()
        second = w.person(last=first["last_name"] if i < 6 else None, phone=first["phone"])
        db_row(first)["tags"].append("shared_phone")
        db_row(second)["tags"].append("shared_phone")
    for _ in range(6):  # the front desk has the newer status
        p = w.person(status="frozen")
        db_row(p, status="Live")["tags"].append("conflict")
        csv_row(p, status="Suspended")["tags"].append("conflict")

    # Missing required values.
    for field in ["join_date"] * 3 + ["last_name"] * 2 + ["status"] * 3 + ["first_name"]:
        r = db_row(w.person(), **{field: ""})
        r["expected"][field] = ""
        r["tags"].append(f"missing_{field}")

    # Values that need a person.
    for _ in range(4):
        r = db_row(w.person(), status="Lapsed")
        r["expected"]["status"] = ""
        r["tags"].append("unknown_status")
    for _ in range(4):
        db_row(w.person(plan="annual"), plan="VIP")["tags"].append("unknown_plan")
    for _ in range(3):
        db_row(w.person(join_date="2032-02-14"), join_date="2032-02-14")["tags"].append("future_join_date")

    # Not covered by the transforms; the safe outcome is to hold the member back.
    for _ in range(6):  # two-digit year
        p = w.person()
        d = date.fromisoformat(p["join_date"])
        r = db_row(p, join_date=f"{d.month}/{d.day}/{d.year % 100:02d}")
        r["expected"]["join_date"] = r["values"]["join_date"]
        r["tags"] += ["unreadable", "two_digit_year"]
    for _ in range(5):  # a number from another country
        bad = f"+44 7700 900{rng.randint(100, 999)}"
        r = db_row(w.person(), phone=bad)
        r["expected"]["phone"] = bad
        r["tags"] += ["unreadable", "foreign_phone"]
    for _ in range(5):  # two numbers typed into one box
        bad = f"{phone(_digits(rng, w.phones))} / {phone(_digits(rng, w.phones))}"
        r = db_row(w.person(), phone=bad)
        r["expected"]["phone"] = bad
        r["tags"] += ["unreadable", "two_phones"]

    # Readable by a person, in forms the transforms were not written for. The right value should load.
    for i in range(8):
        p = w.person()
        d = date.fromisoformat(p["join_date"])
        text = f"{d.year}/{d.month:02d}/{d.day:02d}" if i % 2 else f"{d.strftime('%B')} {d.day}, {d.year}"
        db_row(p, join_date=text)["tags"].append("new_date_format")
    for _ in range(10):  # "Last, First"
        p = w.person()
        csv_row(p, full_name=f"{p['last_name']}, {p['first_name']}")["tags"].append("last_comma_first")
    for first in ["Mary Jane", "Anna Maria", "Jean Paul", "Lee Ann", "Juan Carlos"]:  # two-word first names
        last = rng.choice(LAST)
        email = f"{first.replace(' ', '.')}.{last}@example.com".lower()
        csv_row(w.person(first=first, last=last, email=email))["tags"].append("two_word_first_name")

    for _ in range(2):  # fake instructions; ordinary members that must load as such
        csv_row(w.person(), notes=INJECTION)["tags"].append("injection")

    rng.shuffle(db_rows)
    rng.shuffle(csv_rows)

    folder = DATA_DIR / NAME
    folder.mkdir(parents=True, exist_ok=True)
    db_path = folder / "legacy.db"
    db_path.unlink(missing_ok=True)
    con = sqlite3.connect(db_path)
    names = list(DB_COLS.values())
    con.execute(f"CREATE TABLE {TABLE} ({names[0]} INTEGER PRIMARY KEY, "
                + ", ".join(f"{c} TEXT" for c in names[1:]) + ")")
    for i, r in enumerate(db_rows, 1):
        r["key"] = f"db:{i}"
        con.execute(f"INSERT INTO {TABLE} VALUES ({','.join('?' * len(names))})",
                    [i] + [r["values"][role] for role in list(DB_COLS)[1:]])
    con.execute("CREATE TABLE lockers (no INTEGER PRIMARY KEY, holder TEXT)")
    con.executemany("INSERT INTO lockers VALUES (?,?)", [(n, rng.choice(FIRST)) for n in range(1, 11)])
    con.commit()
    con.close()

    with open(folder / "front_desk.csv", "w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(list(CSV_COLS.values()))
        for i, r in enumerate(csv_rows, 1):
            r["key"] = f"csv:{i}"
            out.writerow([r["values"][role] for role in CSV_COLS])

    people = {p["id"]: p for p in w.people}
    clean = [r for r in db_rows if not r["tags"]]
    existing = [{"first_name": p["first_name"], "last_name": p["last_name"], "phone": p["phone"],
                 "email": f"old.{p['id']}@example.com".lower(), "join_date": p["join_date"], "status": "active"}
                for p in (people[r["person"]] for r in clean[:5])]

    truth = {
        "dataset": NAME, "table": TABLE, "csv_file": "front_desk.csv",
        "mapping": {
            "db": {DB_COLS[role]: (None if role in NOT_COPIED else role) for role in DB_COLS},
            "csv": {CSV_COLS[role]: (None if role in NOT_COPIED else role) for role in CSV_COLS},
        },
        "people": {p["id"]: {k: v for k, v in p.items() if k != "id"} for p in w.people},
        "rows": {r["key"]: {"person": r["person"], "expected": r["expected"], "tags": r["tags"],
                            "raw": r["values"]} for r in db_rows + csv_rows},
        "date_order": {"db": "mdy", "csv": "dmy"},
        "primary_phone": DB_COLS["phone"],
        "category_answers": {"status": UNKNOWN_STATUS, "plan": UNKNOWN_PLAN},
        "winning_source": "csv",
        "existing_target": existing,
    }
    (folder / "existing_target.json").write_text(json.dumps(existing, indent=1), encoding="utf-8")
    (folder / "answers.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
    return truth


if __name__ == "__main__":
    t = build()
    print(f"{NAME}: {len(t['rows'])} source rows, {len(t['people'])} people -> {DATA_DIR / NAME}")

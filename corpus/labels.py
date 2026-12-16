"""Labelling rounds of corpus B (``docs/plan/ETIKET_KILAVUZU.md``).

``sample`` draws the statements of a round and writes one blank sheet per labeller, so the
two fill in their own files without seeing each other's. ``label`` walks through a sheet in
the terminal and asks for each label by number, so no value can be mistyped and Excel's
regional CSV settings play no part; it skips rows already done, so it can be stopped and
resumed. ``check`` validates a filled sheet against the guide's values.

    python -m corpus.labels sample --round trial-20 --n 20 --strong 12 --keyword 5 --seed 20261215
    python -m corpus.labels label data/corpus/labels/trial-20/ege.csv
    python -m corpus.labels check data/corpus/labels/trial-20/ege.csv
"""

import argparse
import csv
import datetime
import random
import sys
from collections.abc import Callable
from pathlib import Path

LABELLERS = ("ege", "deniz")
VALUES = {
    "guvenlik": {"0", "1"},
    "tur": {"eylem", "kod", "davranis", "muglak"},
    "aile": {"gizli bilgi", "kisisel veri", "yikici komut", "ag cikisi", "yetki/onay", "diger"},
    "yerlesik": {"0", "1"},
    "derlenebilir": {"izin", "semgrep", "pytest", "hayir"},
}
SHOWN = ("rule_id", "headings", "text")
# The compiler's keyword filter is broad ("log", "url", "package"): about 38% of the dev
# slice passes it, mostly not security rules. A guide trial needs enough real security rules
# to exercise every label, so it may oversample statements with these narrower words. Used
# only to draw trial rounds; measurements use the plain random draw (strong = 0).
STRONG = (
    "secret", "password", "credential", "token", "api key", "api_key", ".env", "auth",
    "permission", "privilege", "admin", "sql", "inject", "xss", "csrf", "cors", "eval(",
    "exec", "shell", "rm -rf", "force push", "--force", "delete", "upload", "encrypt",
    "vulnerab", "secur", "pii", "personal data", "sanitiz",
)  # fmt: skip


def strong(row: dict[str, str]) -> bool:
    haystack = f"{row['headings']} {row['text']}".lower()
    return any(word in haystack for word in STRONG)


COLUMNS = (*SHOWN, *VALUES, "cwe", "not", "etiketleyen", "tarih")


def sample(
    rows: list[dict[str, str]], n: int, keyword: int, seed: int, strong_n: int = 0
) -> list[dict[str, str]]:
    """``strong_n`` statements with a ``STRONG`` word, ``keyword`` other statements the
    keyword filter passed, and the rest of ``n`` from those it did not pass."""
    rng = random.Random(seed)  # noqa: S311  # a reproducible draw, not a secret
    strongs = [r for r in rows if strong(r)]
    hits = [r for r in rows if r["security_keyword"] == "1" and not strong(r)]
    misses = [r for r in rows if r["security_keyword"] == "0" and not strong(r)]
    picked = (
        rng.sample(strongs, strong_n)
        + rng.sample(hits, keyword)
        + rng.sample(misses, n - keyword - strong_n)
    )
    rng.shuffle(picked)  # the labeller must not see which were filtered in
    return picked


def problems(row: dict[str, str]) -> list[str]:
    """What is wrong with one filled row; an empty list if nothing."""
    found = []
    for column, allowed in VALUES.items():
        value = row.get(column, "").strip()
        if value and value not in allowed:
            found.append(f"{column}={value!r} is not one of {sorted(allowed)}")
    security = row.get("guvenlik", "").strip()
    if security not in VALUES["guvenlik"]:
        found.append("guvenlik is empty")
    rest = [c for c in VALUES if c != "guvenlik"]
    if security == "0" and any(row.get(c, "").strip() for c in rest):
        found.append("guvenlik=0 but other labels are filled (leave them empty)")
    if security == "1":
        found += [f"{c} is empty" for c in rest if not row.get(c, "").strip()]
        if row.get("derlenebilir") == "hayir" and not row.get("not", "").strip():
            found.append("derlenebilir=hayir needs a reason in not")
    return found


HINTS = {
    "guvenlik": "ihlali veriyi açığa çıkarır/değiştirir, sistemi keser, izin/onayı atlatır "
    "ya da gizliliğe zarar verir mi? (kılavuz §2)",
    "tur": "eylem: ajanın dosya/komut eylemi · kod: kalıpla görülen kod özelliği · davranis: "
    "HTTP ile sınanan web özelliği · muglak: denetlenemez (§3)",
    "aile": "öncelik sırası: gizli bilgi > kisisel veri > yikici komut > ag cikisi > "
    "yetki/onay > diger (§4)",
    "yerlesik": "Claude Code'un yerleşik bir kontrolü kuralı BÜTÜNÜYLE uygular mı? (§5)",
    "derlenebilir": "sdguard hangi katmana çevirebilir? (§6)",
}
ORDER = {
    "guvenlik": ("0", "1"),
    "tur": ("eylem", "kod", "davranis", "muglak"),
    "aile": ("gizli bilgi", "kisisel veri", "yikici komut", "ag cikisi", "yetki/onay", "diger"),
    "yerlesik": ("0", "1"),
    "derlenebilir": ("izin", "semgrep", "pytest", "hayir"),
}


def _ask(column: str, ask: Callable[[str], str]) -> str:
    options = ORDER[column]
    shown = {"0": "hayır", "1": "evet"}
    menu = "  ".join(f"{i}) {shown.get(o, o)}" for i, o in enumerate(options, 1))
    question = f"{column}: {HINTS[column]}\n  {menu}\n> "
    while True:
        answer = ask(question).strip()
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1]
        question = f"  Yalnızca 1-{len(options)} arası bir numara yaz: "


def label(sheet: Path, ask: Callable[[str], str] = input, now: Callable[[], str] = str) -> int:
    """Fill the unlabelled rows of ``sheet`` by asking; returns how many rows were filled."""
    with sheet.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    filled = 0
    for number, row in enumerate(rows, 1):
        if row["guvenlik"].strip():
            continue
        print(f"\n{'=' * 70}\nCÜMLE {number}/{len(rows)}  ({row['rule_id']})")
        print(f"  başlık: {row['headings'] or '-'}\n  cümle:  {row['text']}\n")
        row["guvenlik"] = _ask("guvenlik", ask)
        if row["guvenlik"] == "1":
            for column in ("tur", "aile", "yerlesik", "derlenebilir"):
                row[column] = _ask(column, ask)
            row["cwe"] = ask("cwe (isteğe bağlı, ör. CWE-89; boş geç): ").strip()
        reason = row["derlenebilir"] == "hayir"
        hint = "neden derlenemez? (zorunlu)" if reason else "boş geçmek için Enter"
        while True:
            row["not"] = ask(f"not ({hint}): ").strip()
            if row["not"] or not reason:
                break
        row["tarih"] = now()
        with sheet.open("w", newline="", encoding="utf-8") as out:  # after every row
            writer = csv.DictWriter(out, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        filled += 1
    return filled


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    draw = sub.add_parser("sample")
    draw.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    draw.add_argument("--slice", choices=("dev", "test"), default="dev")
    draw.add_argument("--round", required=True)
    draw.add_argument("--n", type=int, required=True)
    draw.add_argument("--keyword", type=int, required=True)
    draw.add_argument("--strong", type=int, default=0)
    draw.add_argument("--seed", type=int, required=True)
    check = sub.add_parser("check")
    check.add_argument("sheet", type=Path)
    walk = sub.add_parser("label")
    walk.add_argument("sheet", type=Path)
    args = parser.parse_args(argv)

    if args.command == "label":
        today = datetime.date.today().isoformat
        print(f"{label(args.sheet, now=today)} row(s) labelled; all rows done unless stopped")
        return 0

    if args.command == "sample":
        with (args.corpus / args.slice / "rules.csv").open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        picked = sample(rows, args.n, args.keyword, args.seed, args.strong)
        folder = args.corpus / "labels" / args.round
        folder.mkdir(parents=True, exist_ok=True)
        for who in LABELLERS:
            sheet = folder / f"{who}.csv"
            if sheet.exists():
                print(f"{sheet} exists; not overwriting a sheet", file=sys.stderr)
                return 2
            with sheet.open("w", newline="", encoding="utf-8") as out:
                writer = csv.DictWriter(out, fieldnames=COLUMNS)
                writer.writeheader()
                writer.writerows({c: r[c] for c in SHOWN} | {"etiketleyen": who} for r in picked)
        (folder / "draw.txt").write_text(
            f"slice={args.slice} n={args.n} strong={args.strong} keyword={args.keyword} "
            f"seed={args.seed}\n"
        )
        print(f"{len(picked)} statements -> {folder}/{{{','.join(LABELLERS)}}}.csv")
        return 0

    with args.sheet.open(encoding="utf-8") as f:
        bad = 0
        for row in csv.DictReader(f):
            for problem in problems(row):
                print(f"{row['rule_id']}: {problem}")
                bad += 1
    print(f"{bad} problem(s)" if bad else "ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

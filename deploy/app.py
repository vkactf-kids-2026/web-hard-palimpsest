import hashlib
import hmac
import random
import re
from dataclasses import dataclass
from functools import lru_cache

from serve import error, reply, run

FOLIOS = 26
VARIANTS = 8
DEPARTMENTS = ("paper", "ink", "proof", "plate")
LABELS = ("Бумага", "Краска", "Корректура", "Формы")
MAX_STATES = 8000


def draw(rng):
    columns = [rng.sample(range(group * FOLIOS, (group + 1) * FOLIOS), FOLIOS)
               for group in (1, 2, 3)]
    correct = list(zip(*columns, strict=True))
    options = []
    for official in correct:
        variants = [official]
        seen = {official}
        while len(variants) < VARIANTS:
            candidate = tuple(group * FOLIOS + rng.randrange(FOLIOS) for group in (1, 2, 3))
            if candidate not in seen:
                variants.append(candidate)
                seen.add(candidate)
        rng.shuffle(variants)
        options.append(variants)
    return correct, options


def profile(options):
    rows = [(folio, *marks) for folio, variants in enumerate(options) for marks in variants]
    supporters = [0] * (4 * FOLIOS)
    for index, row in enumerate(rows):
        for column in row:
            supporters[column] |= 1 << index
    if any(mask.bit_count() < 2 for mask in supporters):
        return 0, 0

    occupied = [sum(1 << column for column in row) for row in rows]
    conflicts = []
    for folio, paper, ink, plate in rows:
        conflicts.append(supporters[folio] | supporters[paper] | supporters[ink] | supporters[plate])
    nodes = 0

    def count(uncovered, available):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_STATES:
            return 2
        if not uncovered:
            return 1
        pending = uncovered
        minimum = len(rows) + 1
        choices = 0
        while pending:
            bit = pending & -pending
            pending ^= bit
            matches = available & supporters[bit.bit_length() - 1]
            weight = matches.bit_count()
            if weight < minimum:
                minimum, choices = weight, matches
                if minimum == 0:
                    return 0
                if minimum == 1:
                    break
        solutions = 0
        while choices:
            bit = choices & -choices
            choices ^= bit
            row = bit.bit_length() - 1
            solutions += count(uncovered ^ occupied[row], available & ~conflicts[row])
            if solutions >= 2:
                break
        return solutions

    total = count((1 << len(supporters)) - 1, (1 << len(rows)) - 1)
    return total, nodes


@lru_cache(maxsize=1)
def reserve_layout():
    rng = random.Random(60215369)
    for _ in range(32):
        official, options = draw(rng)
        total, nodes = profile(options)
        if total == 1 and nodes >= 900:
            return tuple(zip(official, options, strict=True))
    raise RuntimeError("Reserve layout failed validation")


def choose_layout(rng):
    for _ in range(16):
        official, options = draw(rng)
        total, nodes = profile(options)
        if total == 1 and nodes >= 900:
            return list(zip(official, options, strict=True))
    layout = list(reserve_layout())
    rng.shuffle(layout)
    return layout


@dataclass(frozen=True)
class Proof:
    page: str
    impression: str
    printed: tuple
    markup: str


def control(primary, discarded, style):
    if style == 0:
        return (
            '<fieldset disabled><legend>Архивная бирка'
            f'<input type="hidden" name="mark" value="{primary}"></legend>'
            f'<input type="hidden" name="mark" value="{discarded}"></fieldset>'
        )
    if style == 1:
        return (
            '<fieldset><legend>Бирка корректуры</legend>'
            f'<label><input type="radio" name="mark" value="{discarded}"> Снятая</label> '
            f'<label><input type="radio" name="mark" value="{primary}" checked> Утверждённая</label>'
            '</fieldset>'
        )
    return (
        '<label>Припуск <select name="mark" multiple size="2">'
        f'<optgroup label="Аннулирован" disabled><option value="{discarded}" selected>Списан</option></optgroup>'
        f'<option value="{primary}" selected>Вклеен</option></select></label>'
    )


def form(rng, folio, impression, values, codes):
    form_id = f"proof-{folio}-{impression}"
    marks = [codes[v] for v in values]
    decoys = []
    for token in values:
        start = token // FOLIOS * FOLIOS
        alternatives = [codes[i] for i in range(start, start + FOLIOS) if i != token]
        decoys.append(rng.choice(alternatives))
    rng.shuffle(marks)
    source = f'<input type="hidden" form="{form_id}" name="mark" value="{marks[0]}">'
    widget = control(marks[1], decoys[1], rng.randrange(3))
    buttons = (
        f'<button type="submit" name="mark" value="{marks[2]}" data-edition="register">В реестр</button> '
        f'<button type="submit" name="mark" value="{decoys[2]}">Черновик</button>'
    )
    external_first = bool(rng.getrandbits(1))
    button_first = bool(rng.getrandbits(1))
    printed = [marks[2], marks[1]] if button_first else marks[1:]
    if external_first:
        printed.insert(0, marks[0])
    else:
        printed.append(marks[0])
    body = buttons + widget if button_first else widget + buttons
    markup = (
        f'<article class="proof">{source if external_first else ""}'
        f'<form id="{form_id}" data-folio="{folio}" data-impression="{impression}" method="post">'
        f'<h2>Лист {folio} <code>{impression}</code></h2>'
        f'<input type="hidden" form="rejected" name="mark" value="{decoys[0]}">'
        f'{body}<output aria-live="polite"></output></form>'
        f'{"" if external_first else source}</article>'
    )
    return Proof(folio, impression, tuple(printed), markup)


@lru_cache(maxsize=40)
def edition(case):
    rng = case.rng()
    codes = {index: f"{value:04x}" for index, value in enumerate(
        rng.sample(range(1 << 16), 3 * FOLIOS), start=FOLIOS
    )}
    serials = iter(rng.sample(range(1 << 32), FOLIOS * VARIANTS))
    layout = choose_layout(rng)
    chosen = []
    proofs = []
    for number, (legitimate, options) in enumerate(layout, start=1):
        folio = f"{number:02d}"
        for option in options:
            proof = form(rng, folio, f"{next(serials):08x}", option, codes)
            proofs.append(proof)
            if option == legitimate:
                chosen.append(proof)
    rng.shuffle(proofs)
    pages = {department: [proof.markup for proof in proofs[index::len(DEPARTMENTS)]]
             for index, department in enumerate(DEPARTMENTS)}
    journal = "".join(" ".join((proof.page, proof.impression, *proof.printed)) + "\n"
                      for proof in chosen)
    proof_hash = hashlib.sha256(journal.encode("ascii")).hexdigest()
    ticket = {
        "slots": sorted(codes.values()),
        "wards": [{"name": name, "url": f"/press/{case.token}/{department}.html"}
                  for name, department in zip(LABELS, DEPARTMENTS, strict=True)],
    }
    return ticket, pages, proof_hash


def render_ward(department, contents):
    name = LABELS[DEPARTMENTS.index(department)]
    return f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{name} · Второй оттиск</title>
  <link rel="stylesheet" href="/ui.css">
  <link rel="stylesheet" href="/theme.css">
  <script defer src="/panel.js"></script>
</head>
<body data-game="palimpsest-ward">
  <header class="masthead"><div class="shell">
    <span class="station">ТИПОГРАФИЯ / НОЧНАЯ СМЕНА</span><a href="/">К реестру</a>
  </div></header>
  <main class="shell">
    <div class="hero"><div><h1>{name}</h1>
      <p>Кнопка каждой пробы показывает порядок меток в её квитанции.</p>
    </div></div>
    <form id="rejected" hidden></form>
    <div class="proof-grid">{"".join(contents)}</div>
  </main>
</body>
</html>"""


class Palimpsest:
    NAME = "Palimpsest"
    RESOURCE = "press"

    def describe(self, case):
        return edition(case)[0]

    def read(self, case, name, _headers, _method):
        department, suffix, extension = name.partition(".")
        if not suffix or extension != "html" or department not in DEPARTMENTS:
            return error("Цех отсутствует в реестре.", 404)
        return reply(render_ward(department, edition(case)[1][department]),
                     content_type="text/html; charset=utf-8")

    def accept(self, case, answer):
        return (
            re.fullmatch(r"[0-9a-f]{64}", answer) is not None
            and hmac.compare_digest(answer, edition(case)[2])
        )


if __name__ == "__main__":
    run(Palimpsest())

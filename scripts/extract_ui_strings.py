"""Extract UI strings that are not clearly English, for manual review.

Scans the templates, static JS and Python sources for user-visible strings,
then keeps only those that look French or contain non-ASCII characters. Every
candidate carries a file:line location so it can be edited in place.

Output: ui_strings_review.csv (UTF-8 with BOM, Excel friendly).
"""

import ast
import bisect
import csv
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "ui_strings_review.csv"

TEMPLATE_FILES = sorted(ROOT.glob("templates/*.jinja"))
JS_FILES = sorted(ROOT.glob("static/*.js"))
PY_FILES = [
    ROOT / "app.py",
    ROOT / "local_slideshow.py",
    ROOT / "background_updater.py",
    ROOT / "platform_utils.py",
    ROOT / "stop.py",
]
PY_FILES += sorted((ROOT / "utils").glob("*.py"))
PY_FILES = [p for p in PY_FILES if p.exists()]

# ---------------------------------------------------------------------------
# French detection
# ---------------------------------------------------------------------------

ACCENT_RE = re.compile(r"[À-ÖØ-öø-ÿĀ-ž]")

# Words that are French but do not exist (or are very rare) in English.
STRONG_WORDS = {
    "aucun", "aucune", "aucuns", "aucunes", "aussi", "aujourd", "autre",
    "autres", "avant", "avec", "avoir", "bien", "chaque", "chez", "choisir",
    "connexion", "dossier", "dossiers", "demain", "depuis", "dessus",
    "dessous", "diaporama", "donc", "dont", "encore", "ensuite", "entre",
    "erreur", "erreurs", "etre", "fait", "faites", "fichier", "fichiers",
    "hier", "ici", "jamais", "jeudi", "lundi", "mardi", "matin", "merci",
    "mercredi", "mettre", "mois", "nuit", "notre", "nous", "nouveau",
    "nouvelle", "parametre", "parametres", "pas", "pendant", "peut",
    "peuvent", "plusieurs", "pourquoi", "prendre", "puis", "quand",
    "reinitialiser", "samedi", "semaine", "seulement", "soir", "sont",
    "sous", "supprimer", "toujours", "tous", "tout", "toute", "toutes",
    "tres", "utilisateur", "utilisateurs", "vendredi", "veuillez", "voici",
    "voila", "votre", "vos", "toujours", "egalement", "desormais",
    "sauvegarder", "restaurer", "effacer", "reessayer", "chargement",
    "aucunement", "egalement", "activer", "desactiver", "afficher",
    "affichage", "reglage", "reglages", "langue", "langues", "reseau",
    "diaporamas", "annuler", "ajouter", "enregistrer", "musique",
    "dimanche", "janvier", "fevrier", "mars", "avril", "mai", "juin",
    "juillet", "aout", "septembre", "octobre", "novembre", "decembre",
    "aujourdhui", "celui", "celle", "ceux", "celles", "ceci", "cela",
}

# Words shared with English. They only count when a French function word
# (WEAK_WORDS) is present too, e.g. "Photo(s)" plus a French connector.
MEDIUM_WORDS = {
    "photo", "photos", "image", "images", "video", "videos", "source",
    "sources", "mode", "modes", "option", "options", "date", "dates",
    "message", "messages", "playlist", "playlists", "film", "films",
}

# Ambiguous words: common in English too, so two of them are needed.
WEAK_WORDS = {
    "le", "la", "les", "un", "une", "des", "du", "de", "et", "ou", "au",
    "aux", "ce", "cet", "cette", "ces", "qui", "que", "quoi", "est", "sont",
    "il", "elle", "ils", "elles", "je", "tu", "mon", "ma", "mes", "ton",
    "ta", "tes", "son", "sa", "ses", "leur", "leurs", "ne", "par", "dans",
    "sur", "sans", "pour", "vers", "afin", "selon", "sauf", "apres",
    "avant", "alors", "ainsi", "autre", "meme", "deja", "tre", "soit",
    "eux", "y", "en", "se", "si",
}

ELISION_RE = re.compile(r"(?<![\w])(?:d|l|j|m|n|s|t|c|qu)'[a-zà-ÿ]", re.IGNORECASE)
WORD_RE = re.compile(r"[a-zà-ÿ]+(?:'[a-zà-ÿ]+)?", re.IGNORECASE)

# A single one of these is already suspicious in an English UI string
# (a single French connector in an otherwise English string) is enough on its own.
HIGH_SIGNAL_WORDS = {
    "de", "des", "du", "et", "ou", "avec", "pour", "dans", "sur",
    "aux", "une", "est", "sont", "dont", "cette", "ces", "leur", "leurs",
    "ne", "pas", "qui", "que", "vers", "chez", "afin",
}


def normalize(text):
    text = text.replace("\u2019", "'").replace("\u02bc", "'")
    return text.lower()


def french_reason(text):
    """Return a short reason when the string is not clearly English."""
    if not text:
        return None

    raw = html.unescape(text)
    low = normalize(raw)

    if "Ã" in raw or re.search(
        r"[âÂ][\u0080-\u00bf\u0152-\u0178\u2000-\u20ff]", raw
    ):
        return "mojibake (garbled non-ASCII text)"

    accents = sorted({ch for ch in raw if ACCENT_RE.match(ch)})
    if accents:
        return "accented: " + "".join(accents)

    if "«" in raw or "»" in raw:
        return "French quotes"

    if ELISION_RE.search(low):
        return "French elision (d'/l'/qu')"

    words = WORD_RE.findall(low)
    strong = {w for w in words if w in STRONG_WORDS}
    medium = {w for w in words if w in MEDIUM_WORDS}
    weak = {w for w in words if w in WEAK_WORDS}

    if strong:
        return "french words: " + ", ".join(sorted(strong)[:4])
    if medium and weak:
        return "french words: " + ", ".join(sorted(medium | weak)[:4])
    if len(weak) >= 2:
        return "french words: " + ", ".join(sorted(weak)[:4])
    high = weak & HIGH_SIGNAL_WORDS
    if high:
        return "french word: " + ", ".join(sorted(high)[:2])
    return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def mask(match):
    """Replace a match with spaces, keeping newlines so offsets stay valid."""
    return re.sub(r"[^\n]", " ", match.group(0))


def line_index(text):
    starts = [0]
    for m in re.finditer(r"\n", text):
        starts.append(m.end())

    def line_of(pos):
        return bisect.bisect_right(starts, pos)

    return line_of


def clean_text(text):
    text = text.replace("&nbsp;", " ")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def unquote(literal):
    """Turn a quoted literal (quotes included) into plain text."""
    try:
        value = ast.literal_eval(literal)
        return value if isinstance(value, str) else str(value)
    except Exception:
        return literal[1:-1]


def is_noise(value):
    if not value or len(value) < 2:
        return True
    if len(value) > 300:
        return True
    if not re.search(r"[A-Za-zÀ-ÿ]", value):
        return True
    if re.match(r"^https?://", value) or value.startswith(("www.", "mailto:")):
        return True
    if re.match(r"^[\w./\\-]+\.(css|js|png|jpg|jpeg|svg|ico|json|html?)$", value):
        return True
    if re.match(r"^[\d\s.,:;/%+\-_()°]+$", value):
        return True
    # Routes, file paths, MIME types and dotted identifiers are not UI text.
    if (
        " " not in value
        and re.search(r"[/\\<>:{}%*]", value)
        and re.match(r"^[A-Za-z0-9_./\\<>:{}%+\-*]+$", value)
    ):
        return True
    if re.match(r"^[\w.-]+\.(txt|md|po|pot|mo|log|sh|py|csv|xml|ya?ml|db)$", value):
        return True
    # Code identifiers: config keys, element ids, CSS hooks.
    if re.match(r"^[a-z0-9]+(?:_[a-z0-9]+)+$", value):
        return True
    if re.match(r"^(?:tab|group|panel|section|btn|modal|chart|data)-[a-z0-9-]+$", value):
        return True
    return False


ATTR_BLOCKLIST = {
    "class", "id", "style", "href", "src", "srcset", "action", "method",
    "name", "type", "for", "role", "tabindex", "charset", "content", "rel",
    "http-equiv", "dir", "lang", "colspan", "rowspan", "width", "height",
    "min", "max", "step", "pattern", "accept", "autocomplete", "inputmode",
    "target", "enctype", "integrity", "crossorigin", "loading", "decoding",
    "sizes", "media", "xmlns", "viewbox", "fill", "stroke", "d", "value",
    "data-id", "data-index", "data-key", "data-tab", "data-mode",
    "onclick", "onchange", "onsubmit", "onload", "oninput", "onkeyup",
    "onkeydown", "onfocus", "onblur", "onmouseover", "onmouseout",
}

GETTEXT_RE = re.compile(
    r"\b(?:gettext|_)\s*\(\s*(?P<q>['\"])(?P<body>(?:\\.|(?!\1)[^\\])*)\1",
    re.DOTALL,
)
JINJA_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.DOTALL)
TEXT_NODE_RE = re.compile(r">([^<>]+)<", re.DOTALL)
ATTR_RE = re.compile(
    r"(?P<name>[A-Za-z_:][-A-Za-z0-9_:.]*)\s*=\s*(?P<q>[\"'])(?P<val>.*?)(?P=q)",
    re.DOTALL,
)
SCRIPT_BLOCK_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)
STRING_LIT_RE = re.compile(
    r"(?P<q>['\"`])(?P<body>(?:\\.|(?!\1)[^\\])*)\1",
    re.DOTALL,
)


def js_literals(js):
    """Yield (offset, quote, body) for JS string literals.

    A real tokenizer, so comments and quotes inside template literals do not
    desynchronise the scan the way a plain regex does.
    """
    i, n = 0, len(js)
    while i < n:
        ch = js[i]
        if ch == "/" and i + 1 < n and js[i + 1] == "/":
            j = js.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if ch == "/" and i + 1 < n and js[i + 1] == "*":
            j = js.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            start = i
            i += 1
            buf = []
            while i < n:
                c = js[i]
                if c == "\\" and i + 1 < n:
                    buf.append(c)
                    buf.append(js[i + 1])
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                buf.append(c)
                i += 1
            yield start, quote, "".join(buf)
            continue
        i += 1


# ---------------------------------------------------------------------------
# Template extraction
# ---------------------------------------------------------------------------

def extract_from_template(path):
    text = path.read_text(encoding="utf-8")
    line_of = line_index(text)
    found = []

    def add(pos, value, reason):
        value = clean_text(value)
        if is_noise(value):
            return
        found.append((path, line_of(pos), value, reason))

    # Comment-free copy (offsets preserved).
    body = re.sub(r"\{#.*?#\}", mask, text, flags=re.DOTALL)
    body = re.sub(r"<!--.*?-->", mask, body, flags=re.DOTALL)

    # All gettext msgids, in templates and inline JS.
    for m in GETTEXT_RE.finditer(body):
        literal = m.group("q") + m.group("body") + m.group("q")
        value = unquote(literal)
        reason = french_reason(value)
        if reason:
            add(m.start(), value, reason)

    # Script/style removed copy for HTML text and attributes.
    html_body = re.sub(
        r"<script\b[^>]*>.*?</script>", mask, body, flags=re.DOTALL | re.IGNORECASE
    )
    html_body = re.sub(
        r"<style\b[^>]*>.*?</style>", mask, html_body, flags=re.DOTALL | re.IGNORECASE
    )

    # Visible text nodes.
    for m in TEXT_NODE_RE.finditer(html_body):
        residual = clean_text(JINJA_RE.sub(" ", m.group(1)))
        if is_noise(residual):
            continue
        reason = french_reason(residual)
        if reason:
            add(m.start(1), residual, reason)

    # Attribute values (title, placeholder, alt, aria-label, data-confirm...).
    for m in ATTR_RE.finditer(html_body):
        name = m.group("name").lower()
        if name in ATTR_BLOCKLIST:
            continue
        raw = m.group("val")
        if raw.strip().startswith(("{{", "{%")):
            candidate = clean_text(JINJA_RE.sub(" ", raw))
        else:
            candidate = clean_text(raw)
        if is_noise(candidate):
            continue
        reason = french_reason(candidate)
        if reason:
            add(m.start("val"), candidate, reason + f" (attr {name})")

    # Inline JS string literals; Jinja expressions are masked out first so
    # nested quotes in them cannot desynchronise the tokenizer.
    for block in SCRIPT_BLOCK_RE.finditer(body):
        js = JINJA_RE.sub(mask, block.group(1))
        offset = block.start(1)
        for start, quote, raw_body in js_literals(js):
            value = clean_text(unquote(quote + raw_body + quote))
            if is_noise(value):
                continue
            if value.startswith(("{{", "{%")):
                continue
            if value.startswith((".", "#", "[", "<", "{", "/")):
                continue
            reason = french_reason(value)
            if reason:
                add(offset + start, value, reason + " (js)")

    return found


def extract_from_js(path):
    text = path.read_text(encoding="utf-8")
    line_of = line_index(text)

    found = []
    for start, quote, raw_body in js_literals(text):
        value = clean_text(unquote(quote + raw_body + quote))
        if is_noise(value):
            continue
        if value.startswith((".", "#", "[", "<", "{", "/")):
            continue
        reason = french_reason(value)
        if reason:
            found.append((path, line_of(start), value, reason + " (js)"))
    return found


# ---------------------------------------------------------------------------
# Python extraction
# ---------------------------------------------------------------------------

LOG_METHODS = {"debug", "info", "warning", "error", "critical", "exception", "log"}


def extract_from_python(path):
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    skip = set()

    # Standalone string statements are docstrings or dead code, not UI.
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            skip.add(id(node.value))

    # Log messages are diagnostics, not UI.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_log = (
            isinstance(func, ast.Attribute) and func.attr in LOG_METHODS
        ) or (isinstance(func, ast.Name) and func.id == "print")
        if not is_log:
            continue
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            for sub in ast.walk(arg):
                if isinstance(sub, ast.JoinedStr):
                    skip.add(id(sub))
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    skip.add(id(sub))

    found = []

    # f-strings: keep the whole sentence instead of isolated fragments.
    for node in ast.walk(tree):
        if not isinstance(node, ast.JoinedStr):
            continue
        if id(node) in skip:
            continue
        segment = ast.get_source_segment(source, node) or ""
        segment = segment.strip()
        segment = re.sub(r"^[rbufRBUF]{1,2}", "", segment)
        value = clean_text(unquote(segment))
        if is_noise(value):
            continue
        reason = french_reason(value)
        if reason:
            found.append((path, node.lineno, value, reason))
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                skip.add(id(sub))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in skip:
            continue
        value = clean_text(node.value)
        if is_noise(value):
            continue
        reason = french_reason(value)
        if reason:
            found.append((path, node.lineno, value, reason))
    return found


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    rows = []
    for path in TEMPLATE_FILES:
        rows += extract_from_template(path)
    for path in JS_FILES:
        rows += extract_from_js(path)
    for path in PY_FILES:
        rows += extract_from_python(path)

    # One row per unique (file, line, string); keep the first reason.
    seen = set()
    unique = []
    for path, line, value, reason in rows:
        key = (str(path), line, value)
        if key in seen:
            continue
        seen.add(key)
        unique.append((path, line, value, reason))

    unique.sort(key=lambda r: (str(r[0]).lower(), r[1], r[2].lower()))

    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "string", "location", "reason"])
        for index, (path, line, value, reason) in enumerate(unique, start=1):
            rel = path.relative_to(ROOT).as_posix()
            writer.writerow([f"UI{index:04d}", value, f"{rel}:{line}", reason])

    print(f"Wrote {len(unique)} rows to {OUTPUT}")
    by_file = {}
    for path, _line, _value, _reason in unique:
        rel = path.relative_to(ROOT).as_posix()
        by_file[rel] = by_file.get(rel, 0) + 1
    for rel, count in sorted(by_file.items(), key=lambda kv: -kv[1]):
        print(f"  {count:5d}  {rel}")


if __name__ == "__main__":
    main()

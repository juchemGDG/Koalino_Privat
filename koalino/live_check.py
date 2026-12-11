"""Syntaxprüfung beim Tippen (ohne Ausführen, ohne Internet, ohne KI).

Der Editor ruft :func:`check` kurz nach jeder Änderung auf. Gefunden werden nur
Fehler, die Python schon beim *Einlesen* erkennt (SyntaxError, IndentationError,
TabError) – also genau die Fehler, bei denen ein Programm gar nicht erst startet.
Laufzeitfehler (NameError, TypeError …) meldet weiterhin die Konsole.

Die CPython-Meldungen werden in kurze, konkrete deutsche Sätze übersetzt. Für
unbekannte Meldungen greift die allgemeine Lesart aus der Lesetabelle
(:mod:`error_hints`), damit die Erklärung zu der nach dem Ausführen passt.

MicroPython: Geprüft wird mit der Grammatik des Python, in dem Koalino läuft.
MicroPython-Code ist dafür gültiges Python; Sprachmittel, die nur neueres
CPython kennt, werden höchstens *nicht* bemängelt – Fehlalarme entstehen so nicht.
"""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass


@dataclass(frozen=True)
class SyntaxIssue:
    """Ein Syntaxfehler. Zeilen ab 1, Spalten als Zeichenindex ab 0 (Ende exklusiv)."""
    line: int
    col: int
    end_line: int
    end_col: int
    etype: str        # "SyntaxError" | "IndentationError" | "TabError"
    message: str      # Originalmeldung von Python
    text_de: str      # kurze deutsche Erklärung


# (Muster auf die Python-Meldung, deutsche Erklärung). Erste passende Regel gewinnt;
# Gruppen aus dem Muster lassen sich im Text mit {1}, {2} … einsetzen.
_RULES: list[tuple[str, str]] = [
    (r"^expected ':'$",
     "Hier fehlt ein Doppelpunkt (:) – nach if, elif, else, for, while, def und class "
     "steht am Zeilenende immer ein Doppelpunkt."),
    (r"^'(.)' was never closed$",
     "Die Klammer {1} wird nie geschlossen. Zu jeder öffnenden Klammer gehört eine schließende."),
    (r"^closing parenthesis '(.)' does not match opening parenthesis '(.)'",
     "Die schließende Klammer {1} passt nicht zur öffnenden Klammer {2}."),
    (r"^unmatched '(.)'$",
     "Zu dieser Klammer {1} gibt es keine öffnende Klammer."),
    (r"^expected an indented block after '(\w+)' statement on line (\d+)$",
     "Nach „{1}“ in Zeile {2} muss die nächste Zeile eingerückt sein (4 Leerzeichen)."),
    (r"^expected an indented block after function definition on line (\d+)$",
     "Nach „def“ in Zeile {1} muss der Funktionsinhalt eingerückt sein (4 Leerzeichen)."),
    (r"^expected an indented block after class definition on line (\d+)$",
     "Nach „class“ in Zeile {1} muss der Klasseninhalt eingerückt sein (4 Leerzeichen)."),
    (r"^expected an indented block",
     "Hier muss eingerückt werden: Nach einem Doppelpunkt folgt ein eingerückter Block."),
    (r"^unexpected indent$",
     "Diese Zeile ist eingerückt, obwohl hier kein neuer Block beginnt."),
    (r"^unindent does not match any outer indentation level$",
     "Die Einrückung passt zu keiner Ebene darüber – zähle die Leerzeichen "
     "(meist 4, 8, 12 …)."),
    (r"inconsistent use of tabs and spaces",
     "Tabs und Leerzeichen sind in der Einrückung gemischt – rücke einheitlich mit "
     "Leerzeichen ein."),
    (r"^unterminated triple-quoted string literal",
     "Ein Text mit drei Anführungszeichen (\"\"\" oder ''') wird nie geschlossen."),
    (r"^unterminated string literal",
     "Der Text (String) wird nicht beendet – am Ende fehlt das Anführungszeichen."),
    (r"^unterminated f-string literal",
     "Der f-String wird nicht beendet – am Ende fehlt das Anführungszeichen."),
    (r"^Missing parentheses in call to '(\w+)'",
     "{1} braucht Klammern: {1}(…)"),
    (r"Maybe you meant '==' or ':=' instead of '='\?$|Maybe you meant '==' instead of '='\?$",
     "Zum Vergleichen schreibt man == (zwei Gleichheitszeichen). "
     "Ein einzelnes = speichert einen Wert in einer Variablen."),
    (r"^invalid syntax\. Perhaps you forgot a comma\?$",
     "Hier fehlt vermutlich ein Komma zwischen zwei Werten."),
    (r"^invalid syntax\. Did you mean '(\w+)'\?$",
     "Python kennt dieses Wort hier nicht – meintest du „{1}“?"),
    (r"^invalid character '(.)' \(U\+([0-9A-F]+)\)$",
     "Ungültiges Zeichen „{1}“. Oft sind das typografische Anführungszeichen („ “) "
     "oder Zeichen, die beim Kopieren aus Word/PDF mitkommen – einfach neu tippen."),
    (r"^invalid non-printable character",
     "Hier steckt ein unsichtbares Sonderzeichen (z. B. aus Word/PDF kopiert). "
     "Lösche die Stelle und tippe sie neu."),
    (r"^invalid decimal literal$",
     "Zahl und Buchstaben kleben zusammen. Ein Name darf nicht mit einer Ziffer "
     "beginnen, und zwischen Zahl und Name gehört ein Rechenzeichen."),
    (r"^leading zeros in decimal integer literals",
     "Zahlen dürfen nicht mit 0 beginnen – schreibe z. B. 7 statt 07."),
    (r"^'return' outside function$",
     "return darf nur innerhalb einer Funktion (def …) stehen."),
    (r"^'break' outside loop$",
     "break darf nur innerhalb einer Schleife (for/while) stehen."),
    (r"^'continue' not properly in loop$",
     "continue darf nur innerhalb einer Schleife (for/while) stehen."),
    (r"^expected 'except' or 'finally' block$",
     "Zu try: gehört ein except- oder finally-Block."),
    (r"^positional argument follows keyword argument$",
     "Werte ohne Namen müssen vor den benannten (name=wert) stehen."),
    (r"^cannot assign to (function call|literal|expression)",
     "Links vom = muss ein Variablenname stehen – rechts steht der Wert."),
    (r"^expected '\('$",
     "Hier fehlt eine öffnende Klammer ( – z. B. def name(): …"),
    (r"^unexpected EOF while parsing$|^invalid syntax \(unexpected EOF",
     "Das Programm endet mitten in einer Anweisung – fehlt eine schließende Klammer?"),
    (r"^illegal target for annotation$",
     "Vor diesem Doppelpunkt steht etwas, das hier nicht erlaubt ist. Zwei Befehle in "
     "einer Zeile trennt man mit ; (Semikolon), nicht mit :"),
    (r"^invalid syntax$",
     "Python versteht diese Stelle nicht – prüfe Schreibweise, Klammern und Doppelpunkte."),
]


def explain(etype: str, message: str) -> str:
    """Deutsche Erklärung zu einer Python-Compile-Meldung."""
    for pattern, text in _RULES:
        m = re.search(pattern, message)
        if m:
            return text.format(None, *m.groups())
    try:
        from .error_hints import analyze
        hint = analyze(f"{etype}: {message}")
        if hint and hint.lesart:
            return hint.lesart
    except Exception:
        pass
    return "Python kann diese Stelle nicht lesen – prüfe die Schreibweise."


def check(source: str) -> SyntaxIssue | None:
    """Erster Syntaxfehler in ``source`` oder None, wenn Python den Code lesen kann."""
    if not source.strip():
        return None
    try:
        with warnings.catch_warnings():
            # SyntaxWarnings (z. B. "\d" in Strings) sind keine Fehler und
            # sollen nicht auf stderr landen.
            warnings.simplefilter("ignore")
            compile(source, "<editor>", "exec", dont_inherit=True)
    except SyntaxError as e:
        return _issue_from(e, source)
    except (ValueError, MemoryError, RecursionError):
        return None   # Null-Bytes, extrem tief verschachtelt … – kein Fall fürs Live-Feedback
    return None


def _issue_from(e: SyntaxError, source: str) -> SyntaxIssue:
    lines = source.split("\n")
    n = len(lines)
    line = min(max(e.lineno or n, 1), n)
    text = lines[line - 1]
    col = (e.offset or 1) - 1
    end_line = e.end_lineno or line
    end_col = (e.end_offset or 0) - 1
    if end_line != line or end_col <= col:
        # Kein sinnvoller Bereich (z. B. "expected ':'" am Zeilenende):
        # das letzte Wort davor unterstreichen.
        end_line, end_col = line, col
    col = min(max(col, 0), len(text))
    end_col = min(max(end_col, col), len(text))
    if end_col == col:
        stripped = text.rstrip()
        if col >= len(stripped):
            # Fehler hinter dem Zeilenende → letztes Wort markieren
            end_col = len(stripped)
            col = len(re.sub(r"\S+$", "", stripped))
        else:
            end_col = col + 1
        if col == end_col:          # leere Zeile: ganze Einrückung / Zeile
            col, end_col = 0, len(text)
    etype = type(e).__name__
    if isinstance(e, IndentationError):     # inkl. TabError
        # Ein unterstrichenes Leerzeichen sieht man nicht – die ganze Zeile markieren.
        stripped = text.rstrip()
        end_line = line
        col, end_col = len(stripped) - len(stripped.lstrip()), len(stripped)
        if col == end_col:
            col, end_col = 0, len(text)
    msg = e.msg or ""
    if not isinstance(e, IndentationError):
        sep = _colon_as_separator(lines, line)
        if sep is not None:
            return SyntaxIssue(line=line, col=sep, end_line=line, end_col=sep + 1,
                               etype=etype, message=msg, text_de=_COLON_SEPARATOR)
    return SyntaxIssue(line=line, col=col, end_line=end_line, end_col=end_col,
                       etype=etype, message=msg, text_de=explain(etype, msg))


_COLON_SEPARATOR = ("Zwei Befehle in einer Zeile trennt man mit ; (Semikolon), nicht mit : – "
                    "übersichtlicher ist ein Befehl pro Zeile.")


def _colon_as_separator(lines: list[str], line: int) -> int | None:
    """Spalte eines Doppelpunkts, der als Befehlstrenner gemeint war (``a(): b()``).

    Python meldet dafür nur „illegal target for annotation“ oder „invalid syntax“.
    Ein Doppelpunkt außerhalb von Klammern zählt, wenn das Programm mit ``;`` an
    seiner Stelle in dieser Zeile lesbar wird. Echte Doppelpunkte (``if x:``,
    ``{1: 2}``, ``x: int``) sind davon nicht betroffen: Ersetzt man sie, bleibt der
    Fehler in der Zeile bestehen.
    """
    import io
    import tokenize
    text = lines[line - 1]
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text + "\n").readline))
    except (tokenize.TokenError, SyntaxError):
        return None
    depth = 0
    for tok in tokens:
        if tok.type != tokenize.OP:
            continue
        if tok.string in "([{":
            depth += 1
        elif tok.string in ")]}":
            depth -= 1
        elif tok.string == ":" and depth == 0:
            col = tok.start[1]
            trial = lines[:]
            trial[line - 1] = text[:col] + ";" + text[col + 1:]
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    compile("\n".join(trial), "<editor>", "exec", dont_inherit=True)
            except SyntaxError as e2:
                if (e2.lineno or 0) <= line:
                    continue   # Fehler bleibt in dieser Zeile (oder davor)
            except (ValueError, MemoryError, RecursionError):
                return None
            return col
    return None

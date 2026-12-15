"""shell_parse — découpe et dépliage des commandes shell pour les hooks PreToolUse.

Port Python (stdlib uniquement) des parseurs d'ECC :

* ``scripts/lib/shell-split.js`` (``splitShellSegments``) → :func:`split_segments` ;
* ``scripts/lib/shell-substitution.js`` (``extractCommandSubstitutions``,
  ``extractSubshellGroups``, ``extractBraceGroups``) → fonctions ``extract_*`` ;
* ``scripts/hooks/gateguard-fact-force.js`` (``classifyDestructiveCommand``,
  ``isDestructiveBash``) et ``scripts/lib/powershell-destructive-command.js``
  (``classifyPowerShellDestructiveCommand``) → :func:`classify_destructive`
  (sous-ensemble : voir la docstring de la fonction) ;
* ``scripts/hooks/block-no-verify.js`` : l'idée « une donnée littérale envoyée
  dans un shell est une commande » (``echo '…' | sh``, ``cat <<EOF | bash``,
  ``bash <<< '…'``, ``'…' | pwsh -Command -``).

Les hooks de SDD-Pro (``block_env_bypass``, ``block_secret_access``,
``block_state_forgery``, ``confine_reverse_agents``, ``confine_reviewers``)
analysent la ligne de commande par regex. Ce module leur donne, EN PLUS de la
commande brute, toutes les sous-commandes qu'un shell exécuterait
(:func:`expand_nested`) et une forme sans quotes ni échappements
(:func:`normalize`).

Principe fail-safe : ce module n'autorise jamais rien. En cas de doute (quote
non fermée, imbrication plus profonde que ``max_depth``, ``-EncodedCommand``
indécodable), :func:`expand_nested` ajoute la commande brute à sa liste et
:func:`expand_nested_ex` lève le drapeau ``uncertain`` — un hook en liste
blanche refuse alors, un hook en liste noire continue de voir la commande brute.

Hors périmètre (pas un interpréteur) : valeur d'une variable à l'exécution
(``$x``, ``%X%``), sortie d'une commande (``$(echo … | base64 -d)``), script
écrit sur disque puis exécuté, alias/fonctions définis dans un profil.
"""
from __future__ import annotations

import base64
import binascii
import re
import shlex
from dataclasses import dataclass, field
from typing import Callable

__all__ = [
    "nested_whitelist_violation",
    "RULE_IDS",
    "classify_destructive",
    "expand_nested",
    "expand_nested_ex",
    "extract_brace_groups",
    "extract_command_substitutions",
    "extract_subshell_groups",
    "decode_encoded_command",
    "normalize",
    "split_segments",
    "tokens",
]

DEFAULT_MAX_DEPTH = 4

# --------------------------------------------------------------------------- #
# ANSI-C quoting  $'...'
# --------------------------------------------------------------------------- #

_ANSI_C_ESCAPES = {"a": "\x07", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f",
                   "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_ANSI_C_TOKEN_RE = re.compile(
    r"\\(x[0-9A-Fa-f]{1,2}|[0-7]{1,3})|\\(u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|c[\s\S]|[\s\S])|[^\\]+|\\")


def _ansi_c_escape(code: str, escape: str) -> str:
    if code[0] in "uU" and len(code) > 1:
        value = int(code[1:], 16)
        return chr(value) if value <= 0x10FFFF else escape
    if code[0] == "c" and len(code) > 1:
        return chr(ord(code[1]) & 0x1F)
    if code in _ANSI_C_ESCAPES:
        return _ANSI_C_ESCAPES[code]
    return code if code in "\\'\"?" else escape


def _decode_ansi_c(text: str) -> str | None:
    """Texte d'un ``$'...'`` décodé comme bash, ou None si les octets ne sont pas UTF-8."""
    chunks: list[bytes] = []
    for m in _ANSI_C_TOKEN_RE.finditer(text):
        byte, code = m.group(1), m.group(2)
        if byte is not None:
            val = int(byte[1:], 16) if byte[0] == "x" else int(byte, 8) & 0xFF
            chunks.append(bytes([val]))
        elif code is not None:
            chunks.append(_ansi_c_escape(code, m.group(0)).encode("utf-8", "surrogatepass"))
        else:
            chunks.append(m.group(0).encode("utf-8", "surrogatepass"))
    try:
        return b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError:
        return None


_ANSI_C_QUOTED_RE = re.compile(r"\$'((?:\\[\s\S]|[^'\\])*)'")


# --------------------------------------------------------------------------- #
# Lecture d'un mot (délimiteur de heredoc)
# --------------------------------------------------------------------------- #

def _read_word(cmd: str, start: int) -> tuple[str | None, bool, int] | None:
    """(mot sans quotes | None si non UTF-8, quoté ?, fin) ; None si quote non fermée."""
    word: list[str] = []
    quote: str | None = None
    quoted = False
    utf8 = True
    i, n = start, len(cmd)
    while i < n:
        ch = cmd[i]
        if not quote and ch == "$" and cmd.startswith("$$", i):
            word.append("$$")
            i += 2
            continue
        ansi = _ANSI_C_QUOTED_RE.match(cmd, i) if (not quote and ch == "$") else None
        if quote:
            if quote == '"' and ch == "\\" and i + 1 < n and cmd[i + 1] in '$`"\\\n':
                i += 1
                if cmd[i] != "\n":
                    word.append(cmd[i])
            elif ch == quote:
                quote = None
            else:
                word.append(ch)
        elif ansi:
            decoded = _decode_ansi_c(ansi.group(1))
            if decoded is None:
                utf8 = False
            else:
                word.append(decoded.split("\0", 1)[0])
            quoted = True
            i = ansi.end()
            continue
        elif ch in "'\"":
            quote, quoted = ch, True
        elif ch == "$" and i + 1 < n and cmd[i + 1] == '"':
            pass
        elif ch == "\\" and i + 1 < n:
            i += 1
            if cmd[i] != "\n":
                word.append(cmd[i])
                quoted = True
        elif ch in " \t\n|&;()<>":
            break
        else:
            word.append(ch)
        i += 1
    if quote:
        return None
    return ("".join(word) if utf8 else None), quoted, i


@dataclass
class _Heredoc:
    text: str
    delimiter: str | None
    strip_tabs: bool
    expands: bool


def _heredoc_at(cmd: str, index: int) -> _Heredoc | None:
    if (index > 0 and cmd[index - 1] == "<") or (index + 2 < len(cmd) and cmd[index + 2] == "<"):
        return None
    i = index + 2
    strip = i < len(cmd) and cmd[i] == "-"
    if strip:
        i += 1
    while i < len(cmd) and cmd[i] in " \t":
        i += 1
    w = _read_word(cmd, i)
    if not w or (not w[0] and not w[1]):
        return None
    return _Heredoc(cmd[index:w[2]], w[0], strip, not w[1])


def _end_of_parens(cmd: str, index: int) -> int:
    depth = 0
    quote: str | None = None
    i = index
    while i < len(cmd):
        ch = cmd[i]
        if ch == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _end_of_arithmetic(cmd: str, index: int) -> int:
    end = _end_of_parens(cmd, index)
    return end if end != -1 and cmd[end - 2] == ")" else -1


def _heredoc_body_substitutions(body: str) -> list[str]:
    """``$(...)`` et backticks d'un corps de heredoc expansé (quotes = texte)."""
    out: list[str] = []
    i = 0
    while i < len(body):
        back = body[i] == "`"
        if body[i] == "\\":
            i += 2
        elif back or (body[i] == "$" and body.startswith("$(", i)):
            if back:
                j = body.find("`", i + 1)
                end = j + 1 if j >= 0 else 0
            else:
                end = _end_of_parens(body, i + 1)
            if end <= 0:
                break
            out.append(body[i + 1:end - 1] if back else body[i + 2:end - 1])
            i = end
        else:
            i += 1
    return out


def _is_escaped(cmd: str, index: int) -> bool:
    count = 0
    j = index - 1
    while j >= 0 and cmd[j] == "\\":
        count += 1
        j -= 1
    return count % 2 == 1


def _starts_word(cmd: str, index: int, current: str) -> bool:
    if current == "":
        return True
    before = index - 1
    while before >= 1 and cmd[before] == "\n" and cmd[before - 1] == "\\" and not _is_escaped(cmd, before - 1):
        before -= 2
    return before < 0 or (cmd[before] in " \t\n;&|(" and not _is_escaped(cmd, before))


def _literal_span_end(cmd: str, index: int, at_word_start: bool) -> int:
    if cmd[index] == "#" and at_word_start:
        nl = cmd.find("\n", index)
        return len(cmd) if nl == -1 else nl
    if cmd.startswith("((", index):
        return _end_of_arithmetic(cmd, index)
    return -1


def _ends_in_escape(text: str) -> bool:
    count = 0
    while count < len(text) and text[len(text) - 1 - count] == "\\":
        count += 1
    return count % 2 == 1


# --------------------------------------------------------------------------- #
# Découpage en segments
# --------------------------------------------------------------------------- #

@dataclass
class _Seg:
    text: str = ""
    #: Séparateur qui précède le segment : "" (début), ";" ou "|" (pipeline).
    sep: str = ""
    #: Corps des heredocs ouverts par ce segment : (corps, expansé ?).
    heredocs: list[tuple[str, bool]] = field(default_factory=list)


def _read_heredoc_bodies(cmd: str, start: int,
                         pending: list[tuple[_Seg, _Heredoc]]) -> tuple[int, list[str]]:
    end = start
    subs: list[str] = []
    n = len(cmd)
    for seg, hd in pending:
        body_start = end
        body_end = n
        while end < n:
            line_start = end
            line = ""
            while True:
                nl = cmd.find("\n", end)
                line_end = n if nl == -1 else nl
                part = cmd[end:line_end]
                end = line_end + 1
                if not hd.expands or nl == -1 or not _ends_in_escape(part):
                    line += part
                    break
                line += part[:-1]
            cmp = line.lstrip("\t") if hd.strip_tabs else line
            if hd.delimiter is not None and cmp == hd.delimiter:
                body_end = line_start
                break
        body = cmd[body_start:min(body_end, n)]
        if body.endswith("\n"):
            body = body[:-1]
        seg.heredocs.append((body, hd.expands))
        if hd.expands:
            subs.extend(_heredoc_body_substitutions(body))
    return min(end, n), subs


def _split(cmd: str) -> tuple[list[_Seg], bool]:
    """Segments + drapeau « quote non fermée ». Port de ``splitShellSegments``,
    avec en plus la coupure sur ``|`` (pipeline) et les corps de heredoc
    rattachés au segment qui les ouvre."""
    segs: list[_Seg] = []
    cur: list[str] = []
    seg = _Seg()
    quote: str | None = None
    pending: list[tuple[_Seg, _Heredoc]] = []
    n = len(cmd)
    i = 0

    def flush(next_sep: str) -> None:
        nonlocal seg, cur
        text = "".join(cur).strip()
        if text:
            seg.text = text
            segs.append(seg)
        seg = _Seg(sep=next_sep)
        cur = []

    while i < n:
        ch = cmd[i]
        if quote:
            if ch == "\\" and i + 1 < n and (quote == "$'" or (quote == '"' and cmd[i + 1] in '$`"\\\n')):
                cur.append(cmd[i:i + 2])
                i += 2
                continue
            if ch == ("'" if quote == "$'" else quote):
                quote = None
            cur.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            cur.append(cmd[i:i + 2])
            i += 2
            continue
        if ch == "$" and cmd.startswith("$$", i):
            cur.append("$$")
            i += 2
            continue
        if ch == "$" and cmd.startswith("$'", i):
            quote = "$'"
            cur.append("$'")
            i += 2
            continue
        if ch in "'\"":
            quote = ch
            cur.append(ch)
            i += 1
            continue
        nxt = cmd[i + 1] if i + 1 < n else ""
        prev = cmd[i - 1] if i > 0 else ""
        span = _literal_span_end(cmd, i, ch == "#" and _starts_word(cmd, i, "".join(cur)))
        if span != -1:
            cur.append(cmd[i:span])
            i = span
            continue
        hd = _heredoc_at(cmd, i) if (ch == "<" and nxt == "<") else None
        if hd:
            pending.append((seg, hd))
            cur.append(hd.text)
            i += len(hd.text)
            continue
        if ch == "\n":
            flush(";")
            end, subs = _read_heredoc_bodies(cmd, i + 1, pending)
            pending = []
            for sub in subs:
                sub_segs, _ = _split(sub)
                for s in sub_segs:
                    s.sep = ";"
                    segs.append(s)
            i = end
            continue
        if (ch == "&" and nxt == "&") or (ch == "|" and nxt == "|"):
            flush(";")
            i += 2
            continue
        if ch == ";":
            flush(";")
            i += 1
            continue
        if ch == "|":
            if prev == ">":
                cur.append(ch)  # `>|` (noclobber)
                i += 1
                continue
            flush("|")
            i += 2 if nxt == "&" else 1
            continue
        if ch == "&":
            if nxt == ">" or prev == ">" or not "".join(cur).strip():
                # redirection, ou opérateur d'appel PowerShell `& cmd` en tête
                # de segment (en bash, `&` en tête est une erreur de syntaxe)
                cur.append(ch)
                i += 1
                continue
            flush(";")
            i += 1
            continue
        cur.append(ch)
        i += 1
    flush("")
    return segs, quote is not None


def split_segments(cmd: str) -> list[str]:
    """Découpe aux opérateurs de contrôle (``;``, ``&&``, ``||``, ``|``, ``&``,
    saut de ligne) HORS quotes et échappements.

    Les redirections (``2>&1``, ``&>``, ``>&``, ``>|``) ne coupent pas. Le
    corps d'un heredoc est de la donnée : il n'est pas un segment, sauf les
    substitutions ``$(…)`` / backticks d'un heredoc expansé (délimiteur non
    quoté), que bash exécute en lisant le corps.
    """
    if not isinstance(cmd, str) or not cmd:
        return []
    return [s.text for s in _split(cmd)[0]]


# --------------------------------------------------------------------------- #
# Substitutions, sous-shells, groupes { …; }  (port de shell-substitution.js)
# --------------------------------------------------------------------------- #

def _read_backtick(source: str, start: int) -> tuple[str, int]:
    body: list[str] = []
    i = start + 1
    while i < len(source):
        ch = source[i]
        if ch == "\\":
            if i + 1 < len(source):
                body.append(source[i:i + 2])
                i += 2
            else:
                body.append("\\")
                i += 1
            continue
        if ch == "`":
            break
        body.append(ch)
        i += 1
    return "".join(body), i


def _read_dollar(source: str, start: int) -> tuple[str, int]:
    body: list[str] = []
    depth = 1
    in_s = in_d = False
    i = start + 2
    while i < len(source) and depth > 0:
        ch = source[i]
        if ch == "\\" and not in_s:
            if i + 1 < len(source):
                body.append(source[i:i + 2])
                i += 2
            else:
                body.append("\\")
                i += 1
            continue
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif not in_s and not in_d and ch == "(":
            depth += 1
        elif not in_s and not in_d and ch == ")":
            depth -= 1
        if depth > 0:
            body.append(ch)
            i += 1
    return "".join(body), i


_MAX_GROUP_NESTING = 48


def extract_command_substitutions(text: str | None, literal_outer_quotes: bool = False,
                                  _level: int = 0) -> list[str]:
    """Corps des ``$(…)`` et backticks exécutés (puis leurs corps imbriqués).

    Les quotes simples sont littérales ; ``\\$(`` est échappé.
    """
    source = text or ""
    out: list[str] = []
    in_s = in_d = False
    i = 0
    while i < len(source):
        ch = source[i]
        if ch == "\\" and not in_s:
            i += 2
            continue
        if not literal_outer_quotes and ch == "'" and not in_d:
            in_s = not in_s
            i += 1
            continue
        if not literal_outer_quotes and ch == '"' and not in_s:
            in_d = not in_d
            i += 1
            continue
        if in_s:
            i += 1
            continue
        sub = None
        if ch == "$" and source.startswith("$(", i):
            sub = _read_dollar(source, i)
        elif ch == "`":
            sub = _read_backtick(source, i)
        if sub is None:
            i += 1
            continue
        body, end = sub
        i = end + 1
        if not body.strip():
            continue
        out.append(body)
        if _level < _MAX_GROUP_NESTING:
            out.extend(extract_command_substitutions(body, _level=_level + 1))
    return out


@dataclass
class _Quotes:
    in_single: bool = False
    in_double: bool = False
    ansi_c: bool = False


def _opens_ansi_c(source: str, i: int) -> bool:
    if i < 1 or source[i - 1] != "$":
        return False
    bs = 0
    while i - 2 - bs >= 0 and source[i - 2 - bs] == "\\":
        bs += 1
    return bs % 2 == 0


def _escapes_active(q: _Quotes) -> bool:
    return not q.in_single or q.ansi_c


def _toggle_quote(source: str, i: int, q: _Quotes) -> _Quotes | None:
    ch = source[i]
    if ch == "'" and not q.in_double:
        ins = not q.in_single
        return _Quotes(ins, q.in_double, ins and _opens_ansi_c(source, i))
    if ch == '"' and not q.in_single:
        return _Quotes(q.in_single, not q.in_double, q.ansi_c)
    return None


def _find_paren_span_end(source: str, start: int) -> int:
    q = _Quotes()
    depth = 1
    i = start
    while i < len(source) and depth > 0:
        ch = source[i]
        if ch == "\\" and _escapes_active(q):
            i += 2
            continue
        t = _toggle_quote(source, i, q)
        if t:
            q = t
        elif not q.in_single and not q.in_double:
            depth += 1 if ch == "(" else -1 if ch == ")" else 0
        i += 1
    return min(i, len(source))


def _find_backtick_end(source: str, start: int) -> int:
    i = start
    while i < len(source) and source[i] != "`":
        if source[i] == "\\" and i + 1 < len(source):
            i += 2
            continue
        i += 1
    return min(i, len(source))


def _skip_outer_span(source: str, i: int, q: _Quotes) -> tuple[int, _Quotes]:
    ch = source[i]
    if ch == "\\" and _escapes_active(q):
        return i + 1, q
    t = _toggle_quote(source, i, q)
    if t:
        return i, t
    if q.in_single or q.in_double:
        return i, q
    if ch == "$" and source.startswith("$(", i):
        return _find_paren_span_end(source, i + 2) - 1, q
    if ch == "`":
        return _find_backtick_end(source, i + 1), q
    return -1, q


def _read_group_body(source: str, start: int, opener: str) -> tuple[str, int]:
    q = _Quotes()
    depth = 1
    body: list[str] = []
    i = start
    while i < len(source) and depth > 0:
        ch = source[i]
        prev = source[i - 1] if i > 0 else ""
        if ch == "\\" and _escapes_active(q):
            body.append(source[i:i + 2])
            i = min(i + 2, len(source))
            continue
        t = _toggle_quote(source, i, q)
        if t:
            q = t
        if t or q.in_single or q.in_double:
            body.append(ch)
            i += 1
            continue
        if opener == "(":
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
        else:
            span = -1
            if ch == "$" and source.startswith("$(", i):
                span = _find_paren_span_end(source, i + 2)
            elif ch == "`":
                span = min(_find_backtick_end(source, i + 1) + 1, len(source))
            elif ch == "(":
                span = _find_paren_span_end(source, i + 1)
            if span != -1:
                body.append(source[i:span])
                i = span
                continue
            if ch == "{" and i + 1 < len(source) and source[i + 1].isspace():
                if prev.isspace() or prev in ";|&(":
                    depth += 1
            elif ch == "}" and (prev == ";" or prev.isspace()):
                depth -= 1
                if depth == 0:
                    break
        body.append(ch)
        i += 1
    return "".join(body), i


def extract_subshell_groups(text: str | None, _level: int = 0) -> list[str]:
    """Corps des groupes ``( … )`` (sous-shell bash, groupe/sous-expression
    PowerShell), hors quotes, ``$(…)`` et backticks ; récursif."""
    source = text or ""
    out: list[str] = []
    q = _Quotes()
    i = 0
    while i < len(source):
        skipped, q = _skip_outer_span(source, i, q)
        if skipped != -1:
            i = skipped + 1
            continue
        if source[i] != "(":
            i += 1
            continue
        body, end = _read_group_body(source, i + 1, "(")
        i = end + 1
        if body.strip():
            out.append(body)
            if _level < _MAX_GROUP_NESTING:
                out.extend(extract_subshell_groups(body, _level + 1))
    return out


def _opens_brace_group(source: str, i: int) -> bool:
    if source[i] != "{" or i + 1 >= len(source) or not source[i + 1].isspace():
        return False
    return i == 0 or source[i - 1].isspace() or source[i - 1] in ";|&("


def extract_brace_groups(text: str | None, _level: int = 0) -> list[str]:
    """Corps des groupes ``{ …; }`` (bash) / blocs de script ``{ … }``
    (PowerShell). ``{`` doit être suivi d'un blanc et précédé d'une
    frontière ; ``}`` ferme seulement après ``;`` ou un blanc."""
    source = text or ""
    out: list[str] = []
    q = _Quotes()
    i = 0
    while i < len(source):
        skipped, q = _skip_outer_span(source, i, q)
        if skipped != -1:
            i = skipped + 1
            continue
        if source[i] == "(":
            i = _find_paren_span_end(source, i + 1)
            continue
        if not _opens_brace_group(source, i):
            i += 1
            continue
        body, end = _read_group_body(source, i + 1, "{")
        i = end + 1
        if body.strip():
            out.append(body)
            if _level < _MAX_GROUP_NESTING:
                out.extend(extract_brace_groups(body, _level + 1))
    return out


# --------------------------------------------------------------------------- #
# Normalisation et tokenisation
# --------------------------------------------------------------------------- #

_SMART = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
                        "\u201c": '"', "\u201d": '"', "\u201e": '"',
                        "\u2013": "-", "\u2014": "-", "\u2015": "-"})


def _smart(text: str) -> str:
    return text.translate(_SMART)


def _ansi_c_to_text(text: str) -> str:
    def rep(m: re.Match[str]) -> str:
        dec = _decode_ansi_c(m.group(1))
        return m.group(0) if dec is None else dec.split("\0", 1)[0]
    return _ANSI_C_QUOTED_RE.sub(rep, text)


def normalize(cmd: str) -> str:
    """Forme « dé-quotée » d'une commande, bash, cmd et PowerShell confondus.

    * guillemets typographiques → ASCII, tirets longs → ``-`` ;
    * ``$'…'`` décodé (``$'\\x53DD'`` → ``SDD``), ``$"…"`` → texte ;
    * continuations de ligne ``\\<LF>`` et ``\\`<LF>`` retirées ;
    * échappements retirés en gardant le caractère : ``\\X`` (bash), ``\\`X``
      (PowerShell), ``^X`` (cmd) ;
    * quotes ``'`` et ``"`` retirées (``SDD_AL"LOW"`` → ``SDD_ALLOW``).

    Destinée à la détection par regex, pas à l'exécution : le résultat n'est
    pas une commande équivalente.
    """
    if not cmd:
        return ""
    s = _smart(cmd)
    s = _ansi_c_to_text(s)
    s = re.sub(r"\\\r?\n|`\r?\n", "", s)
    s = re.sub(r"\$(?=\")", "", s)
    s = re.sub(r"\^(.)", r"\1", s, flags=re.DOTALL)
    s = re.sub(r"\\(.)", r"\1", s, flags=re.DOTALL)
    s = re.sub(r"`(.)", r"\1", s, flags=re.DOTALL)
    return re.sub(r"[\"'`\\^]", "", s)


_WIN_PATH_RE = re.compile(r"[\w.:~*?\-]\\[\w.*?\-$]")
_FALLBACK_TOKEN_RE = re.compile(r"\"(?:[^\"\\]|\\.)*\"?|'[^']*'?|\S+")


def tokens(segment: str) -> list[str]:
    """Mots d'un segment, quotes retirées, ``$'…'`` décodé.

    ``shlex`` POSIX, sans échappement antislash si le segment contient un
    chemin Windows (``type secrets\\db.txt``) ; repli sur un découpage simple
    (quotes retirées) si ``shlex`` échoue (quote non fermée).
    """
    s = (segment or "").strip()
    if not s:
        return []
    s = _smart(s)

    def ansi(m: re.Match[str]) -> str:
        dec = _decode_ansi_c(m.group(1))
        if dec is None:
            return m.group(0)
        return "'" + dec.split("\0", 1)[0].replace("'", "'\"'\"'") + "'"
    s = _ANSI_C_QUOTED_RE.sub(ansi, s)
    s = re.sub(r"(?<!\$)\$(?=\")", "", s)
    try:
        lex = shlex.shlex(s, posix=True)
        lex.whitespace_split = True
        lex.commenters = ""
        if _WIN_PATH_RE.search(s):
            lex.escape = ""
        return list(lex)
    except ValueError:
        out = []
        for t in _FALLBACK_TOKEN_RE.findall(s):
            if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
                t = t[1:-1]
            else:
                t = t.strip("'\"")
            out.append(t)
        return out


# --------------------------------------------------------------------------- #
# Dépliage des commandes imbriquées
# --------------------------------------------------------------------------- #

_POSIX_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "ash", "busybox"})
_PS_SHELLS = frozenset({"powershell", "pwsh", "powershell_ise"})
_WRAPPERS = frozenset({"sudo", "doas", "env", "command", "exec", "builtin", "nohup", "time",
                       "timeout", "nice", "ionice", "stdbuf", "xargs", "setsid", "chroot",
                       "unbuffer", "caffeinate", "watch", "&", "call"})
_WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-T", "-R", "-D", "--user", "--group"},
    "doas": {"-u", "-C", "-a"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string", "-a", "--argv0"},
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "-n", "-p"},
    "xargs": {"-I", "-i", "-L", "-n", "-P", "-s", "-d", "-E", "-a", "--arg-file", "--delimiter",
              "--max-args", "--max-procs", "--replace"},
    "exec": {"-a"},
    "stdbuf": {"-i", "-o", "-e"},
    "watch": {"-n", "--interval"},
}
_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")


def _basename(tok: str) -> str:
    name = re.split(r"[\\/]", tok or "")[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".com"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    return name


def _unwrap(toks: list[str]) -> list[str]:
    """Retire les assignations ``X=1`` et les lanceurs (``sudo``, ``env``,
    ``timeout 5``, ``xargs -I X``, ``&`` PowerShell…) en tête de commande."""
    t = list(toks)
    for _ in range(16):
        while t and _ASSIGN_RE.match(t[0]):
            t = t[1:]
        if not t:
            return t
        head = _basename(t[0])
        if head not in _WRAPPERS:
            return t
        value_flags = _WRAPPER_VALUE_FLAGS.get(head, set())
        i = 1
        while i < len(t):
            a = t[i]
            if a == "--":
                i += 1
                break
            if a in value_flags:
                i += 2
                continue
            if a.startswith("-") and len(a) > 1:
                i += 1
                continue
            if head == "env" and _ASSIGN_RE.match(a):
                i += 1
                continue
            if head == "timeout" and re.match(r"^\d+(?:\.\d+)?[smhd]?$", a):
                i += 1
                continue
            if head == "nice" and re.match(r"^-?\d+$", a):
                i += 1
                continue
            break
        t = t[i:]
    return t


def _ps_param(tok: str) -> tuple[str, str | None] | None:
    """(-Name) ou (-Name:valeur) → (nom en minuscules, valeur inline)."""
    if not tok or tok[0] not in "-/" or len(tok) < 2:
        return None
    body = tok.lstrip("-/")
    name, sep, val = body.partition(":")
    return name.lower(), (val if sep else None)


def _is_encoded_flag(name: str) -> bool:
    return name in ("e", "ec", "enc") or (len(name) >= 3 and "encodedcommand".startswith(name))


def _is_command_flag(name: str) -> bool:
    return (name == "c" or (len(name) >= 3 and "command".startswith(name))
            or name in ("cwa", "commandwithargs"))


_B64_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")


def decode_encoded_command(value: str) -> str | None:
    """Décode un ``-EncodedCommand`` (base64 d'UTF-16LE) ; None si invalide."""
    enc = (value or "").strip().strip("'\"")
    if not enc or len(enc) % 4 or not _B64_RE.match(enc):
        return None
    try:
        raw = base64.b64decode(enc, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw or len(raw) % 2:
        return None
    try:
        text = raw.decode("utf-16-le")
    except UnicodeDecodeError:
        return None
    if not text or "\0" in text or "\ufffd" in text:
        return None
    return text


def _strip_script_block(payload: str) -> str:
    p = payload.strip()
    if p.startswith("{") and p.endswith("}"):
        return p[1:-1]
    return payload


def _literal_data(seg: _Seg) -> list[str]:
    """Données littérales qu'un segment écrit sur sa sortie (pour ``… | sh``)."""
    out: list[str] = [body for body, _ in seg.heredocs]
    toks = _unwrap(tokens(seg.text))
    if not toks:
        return out
    head = _basename(toks[0])
    if "<<<" in toks:
        k = toks.index("<<<")
        if k + 1 < len(toks):
            out.append(toks[k + 1])
    elif re.fullmatch(r"<<<\S.*", seg.text.split()[-1] if seg.text.split() else ""):
        out.append(seg.text.split("<<<", 1)[1].strip().strip("'\""))
    if head in ("echo", "write-output", "write-host", "printf", "print", "cat", "type", "gc",
                "get-content", "out-string"):
        args = [a for a in toks[1:] if not re.fullmatch(r"-[neE]+", a)]
        if head == "printf" and args and "%" in args[0]:
            args = args[1:]
        if args and head not in ("cat", "type", "gc", "get-content"):
            out.append(" ".join(args).replace("\\n", "\n"))
    elif len(toks) == 1 and seg.text.strip()[:1] in "'\"@":
        out.append(toks[0])
    elif seg.text.strip().startswith("@(") or seg.text.strip().startswith("@'"):
        out.append(re.sub(r"^@\(|\)$", "", seg.text.strip()).strip().strip("'\""))
    return out


@dataclass
class _Payloads:
    items: list[str] = field(default_factory=list)
    uncertain: bool = False


_SP_PARAMS = frozenset({"-argumentlist", "-args", "-filepath", "-fi", "-arg", "-wait", "-nonewwindow",
                        "-passthru", "-windowstyle", "-workingdirectory", "-verb",
                        "-redirectstandardoutput", "-redirectstandarderror",
                        "-redirectstandardinput", "-credential", "-loaduserprofile",
                        "-usenewenvironment", "-environment"})
_SP_VALUE_PARAMS = frozenset({"-windowstyle", "-workingdirectory", "-verb", "-credential",
                              "-redirectstandardoutput", "-redirectstandarderror",
                              "-redirectstandardinput", "-environment"})
_FIND_EXEC = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
_SCRIPT_STRING_RE = re.compile(
    r"(?:\[\s*scriptblock\s*\]\s*::\s*create|\.\s*invokescript|\binvoke-expression|\biex)"
    r"\s*\(\s*@?(['\"])([\s\S]*?)\1\s*\)",
    re.IGNORECASE,
)


def _nested_payloads(seg: _Seg, prev: _Seg | None) -> _Payloads:
    res = _Payloads()
    toks = _unwrap(tokens(seg.text))
    if not toks:
        return res
    head = _basename(toks[0])
    piped = prev is not None and seg.sep == "|"

    def from_stdin() -> None:
        if piped and prev is not None:
            res.items.extend(_literal_data(prev))

    if head in _POSIX_SHELLS:
        k = next((i for i, a in enumerate(toks[1:], 1)
                  if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", a)), None)
        if k is not None:
            j = k + 1
            while j < len(toks) and (toks[j] == "--" or re.fullmatch(r"[+-]o", toks[j])
                                     or re.fullmatch(r"\+[A-Za-z]+", toks[j])):
                j += 2 if re.fullmatch(r"[+-]o", toks[j]) else 1
            if j < len(toks):
                res.items.append(toks[j])
            else:
                res.uncertain = True
        else:
            if "<<<" in toks and toks.index("<<<") + 1 < len(toks):
                res.items.append(toks[toks.index("<<<") + 1])
            res.items.extend(body for body, _ in seg.heredocs)
            positional = [a for a in toks[1:] if not a.startswith(("-", "+", "<", ">"))]
            if not positional or "-s" in toks:
                from_stdin()
    elif head == "cmd":
        k = next((i for i, a in enumerate(toks[1:], 1) if a.lower() in ("/c", "/k", "/r")), None)
        if k is None:
            k = next((i for i, a in enumerate(toks[1:], 1)
                      if re.match(r"^/[ckr]", a, re.IGNORECASE)), None)
            if k is not None:
                rest = [toks[k][2:]] + toks[k + 1:]
                res.items.append(" ".join(a for a in rest if a and a != "--%"))
            elif len(toks) == 1:
                from_stdin()
        else:
            res.items.append(" ".join(a for a in toks[k + 1:] if a != "--%"))
    elif head in _PS_SHELLS:
        handled = False
        i = 1
        while i < len(toks):
            p = _ps_param(toks[i])
            if p is None:
                if head == "powershell":
                    res.items.append(_strip_script_block(" ".join(toks[i:])))
                    handled = True
                break
            name, inline = p
            if _is_encoded_flag(name):
                val = inline if inline else (toks[i + 1] if i + 1 < len(toks) else "")
                dec = decode_encoded_command(val)
                if dec is None:
                    res.uncertain = True
                else:
                    res.items.append(dec)
                handled = True
                break
            if _is_command_flag(name):
                rest = ([inline] if inline else []) + toks[i + 1:]
                payload = " ".join(rest)
                if payload.strip() in ("", "-"):
                    from_stdin()
                else:
                    res.items.append(_strip_script_block(payload))
                handled = True
                break
            if name in ("file", "f") or (len(name) >= 2 and "file".startswith(name)):
                handled = True
                break
            if name in ("executionpolicy", "ep", "ex", "ver", "version", "psconsolefile",
                        "workingdirectory", "wd", "windowstyle", "w", "settingsfile",
                        "configurationname", "outputformat", "of", "inputformat", "if"):
                i += 1 if inline is not None else 2
                continue
            i += 1
        if not handled:
            from_stdin()
    elif head == "eval":
        if len(toks) > 1:
            res.items.append(" ".join(toks[1:]))
    elif head in ("iex", "invoke-expression"):
        rest = [a for a in toks[1:] if not re.fullmatch(r"-command", a, re.IGNORECASE)]
        if rest:
            res.items.append(" ".join(rest))
        else:
            from_stdin()
    elif head in ("start-process", "saps", "start"):
        args: list[str] = []
        i = 1
        while i < len(toks):
            a = toks[i]
            name = a.lower().split(":", 1)[0]
            if name in _SP_PARAMS or (len(name) > 2 and any(p.startswith(name) for p in _SP_PARAMS)):
                if ":" in a:
                    args.append(a.split(":", 1)[1])
                elif name in _SP_VALUE_PARAMS:
                    i += 1
                i += 1
                continue
            if head == "start" and a.startswith("/"):
                if a.lower() in ("/d", "/node", "/affinity"):
                    i += 1
                i += 1
                continue
            args.append(a)
            i += 1
        parts: list[str] = []
        for a in args:
            parts.extend(x for x in a.split(",") if x.strip()) if "," in a else parts.append(a)
        cleaned = [re.sub(r"^@\(|\)$|^\(|,$", "", a).strip("'\"") for a in parts]
        joined = " ".join(c for c in cleaned if c and c != ",")
        if joined:
            res.items.append(joined.replace("','", " ").replace("', '", " "))
    elif head == "find":
        i = 1
        while i < len(toks):
            if toks[i] in _FIND_EXEC:
                j = i + 1
                argv = []
                while j < len(toks) and toks[j] not in (";", "\\;", "+"):
                    argv.append(toks[j])
                    j += 1
                if argv:
                    res.items.append(" ".join(shlex.quote(a) for a in argv))
                i = j
            i += 1
    for m in _SCRIPT_STRING_RE.finditer(seg.text):
        res.items.append(m.group(2))
    return res


def expand_nested_ex(cmd: str, max_depth: int = DEFAULT_MAX_DEPTH) -> tuple[list[str], bool]:
    """Comme :func:`expand_nested`, plus un drapeau ``uncertain`` (quote non
    fermée, profondeur dépassée, ``-EncodedCommand`` indécodable)."""
    if not isinstance(cmd, str) or not cmd.strip():
        return [], False
    items: list[str] = []
    seen_items: set[str] = set()
    seen_texts: set[str] = set()
    uncertain = False
    leftovers: list[str] = []
    queue: list[tuple[str, int]] = [(cmd, 0)]
    budget = 2000  # garde-fou de coût (commande hostile)

    def add(text: str) -> None:
        t = text.strip()
        if t and t not in seen_items:
            seen_items.add(t)
            items.append(t)

    while queue:
        text, depth = queue.pop(0)
        if text in seen_texts:
            continue
        seen_texts.add(text)
        budget -= 1
        if budget < 0:
            uncertain = True
            leftovers.append(text)
            continue
        segs, unclosed = _split(text)
        if unclosed:
            uncertain = True
        children: list[str] = []
        # enfants DIRECTS seulement : la récursion est celle du BFS (bornée)
        children += extract_command_substitutions(text, _level=_MAX_GROUP_NESTING)
        children += extract_subshell_groups(text, _MAX_GROUP_NESTING)
        children += extract_brace_groups(text, _MAX_GROUP_NESTING)
        for k, seg in enumerate(segs):
            add(seg.text)
            pl = _nested_payloads(seg, segs[k - 1] if k > 0 else None)
            children += pl.items
            uncertain = uncertain or pl.uncertain
        for child in children:
            if not child or not child.strip() or child in seen_texts:
                continue
            if depth + 1 > max_depth:
                uncertain = True
                leftovers.append(child)
                continue
            queue.append((child, depth + 1))
    if uncertain:
        add(cmd)
        for t in leftovers:
            add(t)
    return items, uncertain


_PS_EXPR_HEAD_RE = re.compile(r"^[$\-\[@'\"0-9!]")


def _command_tokens(toks: list[str]) -> list[str] | None:
    """Tokens d'appel de commande d'un segment imbriqué, ou None si le segment
    est une EXPRESSION PowerShell (``$_.Length -gt 0``, ``-not $x``,
    ``'lit'``, ``[Type]::Member``) : rien n'y est invoqué par nom.
    ``$x = cmd …`` → tokens de ``cmd …``."""
    t = [x for x in toks if x not in ("{", "}", "(", ")")]
    for _ in range(4):
        if not t:
            return None
        if t[0].startswith("[") and "::" in t[0]:
            return t  # appel .NET statique : traité comme une commande (hors liste blanche)
        if _PS_EXPR_HEAD_RE.match(t[0]):
            if len(t) >= 3 and t[1] in ("=", "+="):
                t = t[2:]
                continue
            m = re.match(r"^\$[\w:{}]+=(.+)$", t[0])
            if m:
                t = [m.group(1)] + t[1:]
                continue
            return None
        return t
    return None


def nested_whitelist_violation(cmd: str, known_segments: list[str],
                               check: "Callable[[list[str]], str | None]") -> str | None:
    """Applique une liste blanche ``check(tokens) -> raison | None`` à CHAQUE
    sous-commande imbriquée de ``cmd`` (cf. :func:`expand_nested`) que
    l'appelant n'a pas déjà évaluée (``known_segments``).

    Partagé par ``confine_reviewers`` et ``confine_reverse_agents``. Fail-
    closed : une commande incertaine (quote non fermée, imbrication > 4,
    ``-EncodedCommand`` indécodable) est refusée.
    """
    from sdd_lib.shell_write_targets import split_segments as _sw_split
    from sdd_lib.shell_write_targets import tokenize as _sw_tokenize
    try:
        items, uncertain = expand_nested_ex(cmd)
    except Exception:  # noqa: BLE001
        return "commande non analysable"
    if uncertain:
        return ("commande non analysable (quote non fermée, imbrication trop profonde "
                "ou -EncodedCommand indécodable)")
    known = {s.strip() for s in known_segments} | {cmd.strip()}
    for item in items:
        if item in known:
            continue
        try:
            segs = [s.text.strip() for s in _sw_split(item)]
        except Exception:  # noqa: BLE001
            return "sous-commande non analysable"
        for text in segs:
            if not text or text in known:
                continue
            try:
                toks = [t for t in _sw_tokenize(text) if t not in (">", ">>", "<")]
            except Exception:  # noqa: BLE001
                return "sous-commande non analysable"
            ctoks = _command_tokens(toks)
            if ctoks is None:
                continue
            why = check(ctoks)
            if why:
                return f"{why} — sous-commande imbriquée `{text[:80]}`"
    return None


def expand_nested(cmd: str, max_depth: int = DEFAULT_MAX_DEPTH) -> list[str]:
    """Toutes les sous-commandes qu'un shell exécuterait pour ``cmd``.

    Récursif (profondeur ≤ ``max_depth``) sur :

    * les segments (``;``, ``&&``, ``||``, ``|``, ``&``, saut de ligne) ;
    * ``bash|sh|zsh|dash|ksh -c '…'`` (aussi ``-lc``, ``-ec``, après ``--``),
      ``bash <<< '…'``, ``bash <<EOF``, données littérales envoyées dans un
      shell (``echo '…' | sh``, ``cat <<EOF | bash``) ;
    * ``cmd /c|/k …`` ; ``powershell|pwsh -Command|-c|-cwa …`` (aussi
      ``-Command:…``, ``{ … }``, ``'…' | pwsh -Command -``) ;
      ``-EncodedCommand|-enc|-ec|-e`` décodé (base64 UTF-16LE) ;
    * ``eval …``, ``iex|Invoke-Expression …``, ``[scriptblock]::Create('…')``,
      ``.InvokeScript('…')``, ``Start-Process pwsh -ArgumentList '…'`` ;
    * ``$(…)``, backticks, groupes ``( … )`` et ``{ …; }`` ;
    * l'action de ``find -exec …`` ;
    * les lanceurs ``sudo``, ``env``, ``timeout``, ``xargs``, ``nohup``… sont
      retirés avant d'identifier la commande.

    Fail-safe : en cas de doute (cf. :func:`expand_nested_ex`), la commande
    brute est ajoutée à la liste.
    """
    return expand_nested_ex(cmd, max_depth)[0]


# --------------------------------------------------------------------------- #
# Classification destructive (port partiel de gateguard + powershell-destructive)
# --------------------------------------------------------------------------- #

RULE_IDS = {
    "RM_RECURSIVE_FORCE": "bash.rm-recursive-force",
    "GIT_DESTRUCTIVE": "bash.git-destructive",
    "DD": "bash.dd",
    "FIND_EXEC": "bash.find-exec-destructive",
    "SQL": "sql.destructive",
    "REMOVE_RECURSE": "powershell.remove-item.recurse",
    "REMOVE_FORCE": "powershell.remove-item.force",
    "REMOVE_WILDCARD": "powershell.remove-item.wildcard",
    "REMOVE_SPLAT": "powershell.remove-item.splat",
    "PIPELINE_RECURSE": "powershell.remove-item.pipeline-recurse",
    "CLEAR_CONTENT": "powershell.clear-content",
    "CLEAR_DISK": "powershell.clear-disk",
    "FORMAT_VOLUME": "powershell.format-volume",
    "DOTNET_DIRECTORY_DELETE": "powershell.dotnet.directory-delete",
    "DOTNET_FILE_DELETE": "powershell.dotnet.file-delete",
    "CMD_RECURSIVE_DELETE": "powershell.cmd.recursive-delete",
    "DYNAMIC_EXECUTION": "powershell.dynamic-execution",
    "SCAN_DEPTH_EXCEEDED": "powershell.scan-depth-exceeded",
}

_DESTRUCTIVE_SQL_RE = re.compile(
    r"\b(drop\s+(?:table|database|schema)|delete\s+from|truncate|alter\s+table\b[^;]*?\bdrop\s+column)\b",
    re.IGNORECASE)
_SHARED_BRANCHES = frozenset({"main", "master", "develop", "trunk"})


def _short_flag(t: str, letter: str) -> bool:
    return t.startswith("-") and not t.startswith("--") and letter in t[1:]


def _is_destructive_rm(t: list[str]) -> bool:
    if not t or _basename(t[0]) != "rm":
        return False
    r = f = False
    for a in t[1:]:
        if a == "--recursive":
            r = True
        elif a == "--force":
            f = True
        elif a.startswith("-") and not a.startswith("--"):
            r = r or bool(re.search(r"[rR]", a[1:]))
            f = f or "f" in a[1:]
    return r and f


def _git_sub(t: list[str]) -> tuple[str, list[str]] | None:
    if not t or _basename(t[0]) != "git":
        return None
    i = 1
    while i < len(t):
        a = t[i]
        if a in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix"):
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        return a.lower(), t[i + 1:]
    return None


def _push_targets_shared(rest: list[str]) -> bool:
    positional: list[str] = []
    via_flag = False
    i = 0
    while i < len(rest):
        a = rest[i]
        if a == "--repo":
            via_flag = True
            i += 2
            continue
        if a.startswith("--repo="):
            via_flag = True
        elif a in ("-o", "--push-option", "--receive-pack", "--exec"):
            i += 2
            continue
        elif not a.startswith("-"):
            positional.append(a)
        i += 1
    for ref in (positional if via_flag else positional[1:]):
        ref = ref[1:] if ref.startswith("+") else ref
        dst = ref.split(":", 1)[1] if ":" in ref else ref
        dst = dst[len("refs/heads/"):] if dst.startswith("refs/heads/") else dst
        if dst in _SHARED_BRANCHES:
            return True
    return False


def _git_push(rest: list[str]) -> bool:
    lease = force = plus = False
    for a in rest:
        if a == "--force-with-lease" or a.startswith("--force-with-lease="):
            lease = True
        elif a == "--force" or a.startswith("--force=") or _short_flag(a, "f"):
            force = True
        elif re.match(r"^\+(?:[a-zA-Z_/.:]|HEAD)", a):
            plus = True
    return force or (plus and not lease) or (lease and _push_targets_shared(rest))


def _git_branch(rest: list[str]) -> bool:
    d = f = False
    for a in rest:
        if a == "--delete":
            d = True
        elif a == "--force":
            f = True
        elif a.startswith("-") and not a.startswith("--"):
            if "D" in a[1:]:
                return True
            d = d or "d" in a[1:]
            f = f or "f" in a[1:]
    return d and f


def _git_restore(rest: list[str]) -> bool:
    staged = any(a == "--staged" or _short_flag(a, "S") for a in rest)
    worktree = any(a == "--worktree" or _short_flag(a, "W") for a in rest)
    return worktree or not staged


_GIT_RULES = {
    "reset": lambda r: "--hard" in r,
    "checkout": lambda r: any(a in ("--", ".", "--force") or _short_flag(a, "f") for a in r),
    "clean": lambda r: any(a == "--force" or _short_flag(a, "f") for a in r),
    "push": _git_push,
    "commit": lambda r: "--amend" in r,
    "rm": lambda r: any(a.startswith("-") and not a.startswith("--") and re.search(r"[rR]", a[1:]) for a in r),
    "switch": lambda r: any(a in ("--discard-changes", "--force")
                            or (a.startswith("-") and not a.startswith("--") and re.search(r"[fC]", a[1:]))
                            for a in r),
    "branch": _git_branch,
    "stash": lambda r: bool(r) and r[0] in ("drop", "clear"),
    "reflog": lambda r: bool(r) and r[0] in ("expire", "delete"),
    "update-ref": lambda r: "-d" in r or "--delete" in r,
    "restore": _git_restore,
}


def _is_destructive_git(t: list[str]) -> bool:
    sub = _git_sub(t)
    if not sub:
        return False
    rule = _GIT_RULES.get(sub[0])
    return bool(rule and rule(sub[1]))


_FIND_VALUE_PREDICATES = frozenset({
    "-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex",
    "-type", "-xtype", "-maxdepth", "-mindepth", "-mtime", "-mmin", "-atime", "-amin",
    "-ctime", "-cmin", "-newer", "-anewer", "-cnewer", "-used", "-uid", "-gid", "-user",
    "-group", "-perm", "-size", "-inum", "-links", "-fstype", "-context", "-lname", "-ilname",
    "-printf", "-fprint", "-fprint0", "-fls", "-samefile", "-files0-from", "-regextype"})


def _find_exec_destructive(t: list[str]) -> bool:
    if not t or _basename(t[0]) != "find":
        return False
    i = 1
    while i < len(t):
        a = t[i]
        if a == "-fprintf":
            i += 3
            continue
        if a in _FIND_VALUE_PREDICATES:
            i += 2
            continue
        if a in _FIND_EXEC:
            j = i + 1
            argv: list[str] = []
            while j < len(t) and not (t[j] in (";", "\\;") or (t[j] == "+" and argv[-1:] == ["{}"])):
                argv.append(t[j])
                j += 1
            argv = _unwrap(argv)
            if argv:
                base = _basename(argv[0])
                if base in ("rm", "rmdir", "unlink"):
                    return True
                sub = _git_sub(argv)
                if sub and sub[0] == "reset" and "--hard" in sub[1]:
                    return True
            i = j
        i += 1
    return False


def _strip_quoted(text: str) -> str:
    return re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", " ", text)


_SQL_CLIENTS = frozenset({"psql", "mysql", "mariadb", "sqlite3", "sqlcmd", "sqlplus", "cockroach",
                          "clickhouse-client", "duckdb", "mongosh", "invoke-sqlcmd"})


def _bash_destructive(seg: str) -> str | None:
    if _DESTRUCTIVE_SQL_RE.search(_strip_quoted(seg)):
        return RULE_IDS["SQL"]
    raw_t = tokens(seg)
    for t in (raw_t, _unwrap(raw_t)):
        if not t:
            continue
        if _is_destructive_rm(t):
            return RULE_IDS["RM_RECURSIVE_FORCE"]
        if _is_destructive_git(t):
            return RULE_IDS["GIT_DESTRUCTIVE"]
        if _basename(t[0]) == "dd" and any(re.match(r"^(?:if|of)=", a, re.IGNORECASE) for a in t[1:]):
            return RULE_IDS["DD"]
        if _find_exec_destructive(t):
            return RULE_IDS["FIND_EXEC"]
        if _basename(t[0]) in _SQL_CLIENTS and _DESTRUCTIVE_SQL_RE.search(" ".join(t)):
            return RULE_IDS["SQL"]
    return None


_PS_DELETE = frozenset({"remove-item", "remove-itemproperty", "rp", "ri", "rm", "rmdir", "rd", "del", "erase"})
_CMD_DELETE = frozenset({"rd", "rmdir", "del", "erase"})
_PS_DIRECT = {"clear-content": "CLEAR_CONTENT", "clc": "CLEAR_CONTENT",
              "clear-disk": "CLEAR_DISK", "format-volume": "FORMAT_VOLUME"}


def _param_prefix(tok: str, param: str) -> bool:
    if not tok.startswith("-"):
        return False
    name = tok.lstrip("-").split(":", 1)[0].lower()
    return bool(name) and param.startswith(name)


def _enabled_switch(tok: str, param: str) -> bool:
    if not _param_prefix(tok, param):
        return False
    if ":" not in tok:
        return True
    return not re.fullmatch(r"\$?(?:false|null|0)", tok.split(":", 1)[1], re.IGNORECASE)


def _ps_unescape(text: str) -> str:
    """Backticks PowerShell d'obfuscation (``Rem`ove-Item`` → ``Remove-Item``)."""
    return re.sub(r"`(?=[A-Za-z\-.])", "", text)


def _quoted_flags(segment: str) -> tuple[list[str], list[bool]]:
    """Tokens PowerShell + indicateur « token entièrement quoté »."""
    out: list[str] = []
    quoted: list[bool] = []
    for m in re.finditer(r"'(?:''|[^'])*'|\"(?:`.|[^\"`])*\"|[^\s]+", segment):
        t = m.group(0)
        if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
            out.append(t[1:-1])
            quoted.append(True)
        else:
            out.append(t)
            quoted.append(False)
    return out, quoted


def _ps_segment(seg: str, aliases: dict[str, str], scalars: dict[str, str]) -> tuple[list[str], bool, bool]:
    """(règles, supprime ?, -Recurse ?) pour un segment PowerShell."""
    found: list[str] = []
    text = _ps_unescape(_smart(seg)).strip()
    text = re.sub(r"^(?:\[[\w.]+\])?\$[\w:{}\[\].,$]+\s*=\s*", "", text)  # `$x = cmd`
    text = re.sub(r"^return\s+", "", text, flags=re.IGNORECASE)
    toks, quoted = _quoted_flags(text)
    if not toks:
        return found, False, False
    if toks[0] == "&" and len(toks) > 1:
        ref = toks[1]
        if ref.startswith("$") and not ref.startswith("$("):
            name = ref.lower().strip("{}")
            if name in scalars:
                toks = [scalars[name]] + toks[2:]
                quoted = [False] + quoted[2:]
            else:
                found.append(RULE_IDS["DYNAMIC_EXECUTION"])
                return found, False, False
        else:
            toks, quoted = toks[1:], quoted[1:]
    elif quoted[0]:
        return found, False, False
    head = _basename(toks[0].strip("()"))
    if head in aliases:
        toks = [aliases[head]] + toks[1:]
        head = _basename(aliases[head])
    if head in ("iex", "invoke-expression") and len(toks) == 2 and toks[1].startswith("$") and not quoted[1]:
        if toks[1].lower() not in scalars:
            found.append(RULE_IDS["DYNAMIC_EXECUTION"])
    if head in ("iex", "invoke-expression") and len(toks) >= 2 and toks[1].startswith("(") \
            and not re.fullmatch(r"\(\s*['\"][^'\"]*['\"]\s*\)", " ".join(toks[1:])):
        found.append(RULE_IDS["DYNAMIC_EXECUTION"])
    if head in _PS_SHELLS:
        for k, a in enumerate(toks[1:], 1):
            p = _ps_param(a)
            if p and (_is_command_flag(p[0]) or _is_encoded_flag(p[0])):
                val = p[1] if p[1] else (toks[k + 1] if k + 1 < len(toks) else "")
                q = quoted[k + 1] if (not p[1] and k + 1 < len(quoted)) else False
                if val.startswith("$") and not q and val.lower() not in scalars and val != "-":
                    found.append(RULE_IDS["DYNAMIC_EXECUTION"])
                elif q is False and '"' in seg and re.search(r'"[^"]*(?<!`)\$(?!\()(\w+)', seg):
                    m = re.search(r'"[^"]*(?<!`)\$(\w+)', seg)
                    if m and ("$" + m.group(1).lower()) not in scalars:
                        found.append(RULE_IDS["DYNAMIC_EXECUTION"])
                break
    if head in ("start-process", "saps") and any(
            t.startswith("@") and not q for t, q in zip(toks[1:], quoted[1:])):
        found.append(RULE_IDS["DYNAMIC_EXECUTION"])
    if head in ("start-process", "saps"):
        for k, a in enumerate(toks[1:], 1):
            if _param_prefix(a, "argumentlist") and len(a) > 2 and k + 1 < len(toks) \
                    and toks[k + 1].startswith("$") and not quoted[k + 1] \
                    and toks[k + 1].lower() not in scalars:
                found.append(RULE_IDS["DYNAMIC_EXECUTION"])
    if head in _PS_DIRECT:
        found.append(RULE_IDS[_PS_DIRECT[head]])
    deletes = head in _PS_DELETE
    if deletes:
        literal = any(not q and _param_prefix(t, "literalpath") and len(t) > 2
                      for t, q in zip(toks[1:], quoted[1:]))
        for t, q in zip(toks[1:], quoted[1:]):
            if not q and t.startswith("@"):
                found.append(RULE_IDS["REMOVE_SPLAT"])
            elif not q and _enabled_switch(t, "recurse"):
                found.append(RULE_IDS["REMOVE_RECURSE"])
            elif not q and _enabled_switch(t, "force"):
                found.append(RULE_IDS["REMOVE_FORCE"])
            elif not literal and not t.startswith("-") and re.search(r"[*?]", t):
                found.append(RULE_IDS["REMOVE_WILDCARD"])
    if head in _CMD_DELETE and any(re.fullmatch(r"[-/]s", t, re.IGNORECASE) for t in toks[1:]):
        found.append(RULE_IDS["CMD_RECURSIVE_DELETE"])
    recurses = any(not q and _enabled_switch(t, "recurse") for t, q in zip(toks[1:], quoted[1:]))
    return found, deletes, recurses


_PS_SCALAR_RE = re.compile(
    r"(?:^|[;\r\n])\s*(\$\{?[A-Za-z_][\w:]*\}?)\s*=\s*(?:'((?:''|[^'])*)'|\"((?:`[\s\S]|[^`\"])*)\")\s*(?=;|\r?\n|$)")
_PS_ASSIGN_COUNT_RE = re.compile(r"(\$\{?[A-Za-z_][\w:]*\}?)\s*(?:\+=|-=|\*=|/=|%=|=)(?!=)")
_PS_ALIAS_RE = re.compile(r"\b(?:set-alias|new-alias|sal|nal)\b([^;\n|]*)", re.IGNORECASE)


def _ps_scalars(cmd: str) -> dict[str, str]:
    counts: dict[str, int] = {}
    for m in _PS_ASSIGN_COUNT_RE.finditer(cmd):
        k = m.group(1).lower().replace("{", "").replace("}", "")
        counts[k] = counts.get(k, 0) + 1
    out: dict[str, str] = {}
    for m in _PS_SCALAR_RE.finditer(cmd):
        name = m.group(1).lower().replace("{", "").replace("}", "")
        first_ref = re.search(re.escape(m.group(1)) + r"(?![\w])", cmd, re.IGNORECASE)
        if first_ref and first_ref.start() != m.start(1):
            continue
        if m.group(3) is not None and re.search(r"(^|[^`])\$", m.group(3)):
            continue
        val = m.group(2).replace("''", "'") if m.group(2) is not None else re.sub(r"`(.)", r"\1", m.group(3))
        if counts.get(name, 0) == 1:
            out[name] = val
    return out


def _ps_aliases(cmd: str, scalars: dict[str, str]) -> tuple[dict[str, str], bool]:
    aliases: dict[str, str] = {}
    dynamic = False
    for m in _PS_ALIAS_RE.finditer(cmd):
        toks, quoted = _quoted_flags(m.group(1).strip())
        named: dict[str, tuple[str, bool]] = {}
        pos: list[tuple[str, bool]] = []
        bad = False
        i = 0
        while i < len(toks):
            t, q = toks[i], quoted[i]
            if not q and t.startswith("-"):
                nm, _, inline = t.lstrip("-").partition(":")
                nm = nm.lower()
                if nm and "name".startswith(nm) and len(nm) >= 1 and nm != "":
                    key = "name"
                elif len(nm) >= 2 and "value".startswith(nm):
                    key = "value"
                elif nm in ("scope", "sc", "description", "desc", "option", "opt", "erroraction", "ea",
                            "warningaction", "wa", "informationaction", "infa", "progressaction",
                            "proga", "errorvariable", "ev", "warningvariable", "wv",
                            "informationvariable", "iv", "outvariable", "ov", "outbuffer", "ob",
                            "pipelinevariable", "pv"):
                    if not inline:
                        i += 1
                        while i + 1 < len(toks) and toks[i].endswith(","):
                            i += 1
                    i += 1
                    continue
                elif nm in ("force", "fo", "passthru", "pass", "whatif", "wi", "confirm", "cf",
                            "verbose", "vb", "debug", "db"):
                    i += 1
                    continue
                else:
                    bad = True
                    break
                if inline:
                    named[key] = (inline, False)
                    i += 1
                else:
                    named[key] = (toks[i + 1], quoted[i + 1]) if i + 1 < len(toks) else ("", False)
                    i += 2
                continue
            if t.startswith("@") and not q:
                bad = True
                break
            pos.append((t, q))
            i += 1
        name = named.get("name")
        value = named.get("value")
        rest = list(pos)
        if name is None and rest:
            name = rest.pop(0)
        if value is None and rest:
            value = rest.pop(0)
        if rest or bad or name is None or value is None:
            if name is not None:
                aliases[name[0].lower()] = "__dynamic__"
            dynamic = True
            continue
        val, q = value
        if val.startswith("$"):
            if q and m.group(1).count("'") and "'" in m.group(1).split(val)[0][-1:]:
                aliases[name[0].lower()] = val
                continue
            key = val.lower()
            if key in scalars:
                val = scalars[key]
            else:
                val = "__dynamic__"
        aliases[name[0].lower()] = val
    return aliases, dynamic


def classify_destructive(segment: str, tool: str | None = None) -> str | None:
    """Première règle destructive reconnue dans ``segment``, ou None.

    ``tool`` : ``"bash"`` (règles bash seules), ``"powershell"`` (bash +
    PowerShell, comme ``classifyDestructiveCommand`` d'ECC) ou None
    (les deux, par prudence).

    Bash (port de ``isDestructiveBash``) : ``rm -rf`` et variantes,
    ``git reset --hard|checkout --|clean -f|push --force|commit --amend|
    branch -D|stash drop|reflog expire|update-ref -d|restore``, ``dd if=|of=``,
    ``find -exec rm``, SQL destructif (``DROP TABLE``, ``DELETE FROM``,
    ``TRUNCATE``, ``ALTER TABLE … DROP COLUMN``) hors chaînes quotées.

    PowerShell (sous-ensemble de ``classifyPowerShellDestructiveCommand``) :
    ``Remove-Item`` et ses alias (``ri rm rmdir rd del erase rp``) avec
    ``-Recurse``/``-Force`` (abréviations, ``-Force:$false`` exclu), joker,
    splat ; pipeline ``… -Recurse | Remove-Item`` ; ``Clear-Content``/``clc``,
    ``Clear-Disk``, ``Format-Volume`` ; ``[IO.Directory|File]::Delete`` ;
    ``rd|del /s`` (cmd) ; alias ``Set-Alias|New-Alias|sal|nal`` statiques ;
    variables scalaires statiques (``$c='Remove-Item'; & $c -Force``) ;
    exécution dynamique non résoluble (``iex $x``, ``& $x``, ``pwsh -Command
    $x``, ``Start-Process @p``) ; tout le dépliage de :func:`expand_nested`
    (``-EncodedCommand``, ``cmd /c``, ``$(…)``, ``{ … }``, ``( … )``…).
    Non porté : résolution des fonctions/classes/filtres différés,
    ``.Invoke()`` de blocs, ``foreach``/``switch`` sémantiques.
    """
    if not isinstance(segment, str) or not segment.strip():
        return None
    want_bash = tool in (None, "bash", "powershell")
    want_ps = tool in (None, "powershell")
    cmd = _smart(segment)
    if want_ps:
        cmd = re.sub(r"`\r?\n", " ", cmd)  # continuation de ligne PowerShell
        cmd = re.sub(r"<#[\s\S]*?#>", " ", cmd)
        cmd = re.sub(r"(?m)(^|\s)#[^\n]*", r"\1", cmd)
    items, uncertain = expand_nested_ex(cmd)
    findings: list[str] = []
    if uncertain:
        # profondeur d'EncodedCommand dépassée : preuve conservatrice (ECC)
        dec_depth = 0
        cur = cmd
        while dec_depth <= DEFAULT_MAX_DEPTH:
            m = re.search(r"-e\w*[\s:]+([A-Za-z0-9+/=]{8,})", cur, re.IGNORECASE)
            if not m:
                break
            nxt = decode_encoded_command(m.group(1))
            if nxt is None:
                break
            cur = nxt
            dec_depth += 1
        if dec_depth > DEFAULT_MAX_DEPTH:
            return RULE_IDS["SCAN_DEPTH_EXCEEDED"]
    if want_bash:
        for it in items:
            for s in split_segments(it) or [it]:
                r = _bash_destructive(s)
                if r:
                    findings.append(r)
    if want_ps:
        scalars = _ps_scalars(cmd)
        aliases, _ = _ps_aliases(cmd, scalars)
        nested_extra: list[str] = []
        for name, val in scalars.items():
            if re.search(r"(?:\biex|invoke-expression|-c\w*|-command)\s*:?\s*[\"']?" + re.escape(name)
                         + r"(?![\w])", cmd, re.IGNORECASE) or \
               re.search(r"\|\s*&?\s*\$?\w*\s*(?:pwsh|powershell)?", cmd) and \
               re.search(re.escape(name) + r"[\"']?\s*\|", cmd, re.IGNORECASE):
                if not re.search(r"'" + re.escape(name) + r"'|`" + re.escape(name), cmd, re.IGNORECASE):
                    nested_extra.append(val)
            enc = decode_encoded_command(val)
            if enc and re.search(r"-e\w*\s*:?\s*" + re.escape(name), cmd, re.IGNORECASE) \
                    and not re.search(r"[`']" + re.escape(name), cmd):
                nested_extra.append(enc)
        if re.search(r"\[\s*(?:system\.)?io\.directory\s*\]\s*::\s*delete\s*\(", _ps_unescape(cmd), re.IGNORECASE):
            findings.append(RULE_IDS["DOTNET_DIRECTORY_DELETE"])
        if re.search(r"\[\s*(?:system\.)?io\.file\s*\]\s*::\s*delete\s*\(", _ps_unescape(cmd), re.IGNORECASE):
            findings.append(RULE_IDS["DOTNET_FILE_DELETE"])
        all_items = list(items)
        for extra in nested_extra:
            all_items.extend(expand_nested(extra))
        for it in all_items:
            segs = [s.text for s in _split(it)[0]] or [it]
            for s in segs:
                if _quoted_only(s):
                    continue
                f, _, _ = _ps_segment(s, aliases, scalars)
                head = _basename((tokens(s) or [""])[0])
                if aliases.get(head) == "__dynamic__":
                    f.append(RULE_IDS["DYNAMIC_EXECUTION"])
                findings.extend(f)
        for text in [cmd, *nested_extra, *extract_command_substitutions(cmd),
                     *extract_subshell_groups(cmd), *extract_brace_groups(cmd)]:
            segs = _split(text)[0]
            seen_rec = False
            for s in segs:
                if s.sep != "|":
                    seen_rec = False
                _, deletes, recurses = _ps_segment(s.text, aliases, scalars)
                if deletes and s.sep == "|" and seen_rec:
                    findings.append(RULE_IDS["PIPELINE_RECURSE"])
                if recurses and not deletes:
                    seen_rec = True
    if not findings:
        return None
    if RULE_IDS["SQL"] in findings and want_ps and len(set(findings)) > 1:
        findings = [f for f in findings if f != RULE_IDS["SQL"]]
    return findings[0]


def _quoted_only(seg: str) -> bool:
    s = seg.strip()
    return len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"" and s.count(s[0]) == 2

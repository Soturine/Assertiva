"""Ruby source read by its blocks: comments, strings, `%w[…]`, regular expressions and heredocs are blanked (same length), then
every bracket and every block (`do`, `def`, `if` … `end`) is paired. An `if` after its statement opens nothing."""

from __future__ import annotations

import re

from .lexical import Source, blank

_BLOCK = r"(?<![\w.$@:])(?:do|def|class|module|begin|case|if|unless|while|until|for|end)\b(?![?!]|:(?!:)|\s*=>)"
PAIRED = re.compile(rf"[()\[\]{{}}]|{_BLOCK}")
_LITERAL = re.compile(r"[#\"'`/]|%[qQwWiIrxs]?[^\w\s=]|<<[~-]?(?:(?P<quote>[\"'`])(?P<quoted>[^\"'`\n]+)(?P=quote)|(?P<tag>[A-Za-z_]\w*))|\?(?:\\.|[^\s\w]|\w(?!\w))|^=begin\b|^__END__$", re.M)
_CLOSER = {"(": ")", "[": "]", "{": "}", "<": ">"}
_VALUE = re.compile(r"(?:\A|[(\[{,=!&|?:;+\-*<>~%^\n]|(?<![\w.:@$])(?:if|unless|when|and|or|not|return|then|else|elsif|while|until|in|do|puts|raise|yield))[ \t]*\Z")
_MODIFIED = re.compile(r"(?:^|[;=(\[{,|&!]|(?<![\w.:@$])(?:then|else|do|and|or|not|begin|ensure)|<<|->)[ \t]*\Z")
_ENDLESS = re.compile(r"def\s+(?:\w+\.)?(?:\w+[?!]?|[^\w\s(]+)(?P<args>\()?")
_BRACES = re.compile(r"[{}\"'`]")


def _nested(raw: str, at: int) -> int:
    """Where the code of a `#{…}` that starts at ``at`` ends, after its brace."""
    depth = 1
    while found := _BRACES.search(raw, at):
        at, token = found.end(), found.group()
        if token in "{}":
            depth += 1 if token == "{" else -1
            if not depth:
                return at
        else:
            at = _string(raw, at, token, token, token != "'")
    return len(raw)


def _string(raw: str, at: int, opens: str, closes: str, interpolated: bool) -> int:
    """Where a literal whose text starts at ``at`` ends, after its last mark."""
    stop, depth = re.compile(r"\\.|#\{|" + "|".join(map(re.escape, dict.fromkeys((opens, closes)))), re.S), 1
    while found := stop.search(raw, at):
        at, token = found.end(), found.group()
        if token == "#{" and interpolated and closes != "{":
            at = _nested(raw, at)
        elif token == closes:
            depth -= 1
            if not depth:
                return at
        elif token == opens:
            depth += 1
    return len(raw)


def _hidden(raw: str) -> str:
    out, at, waiting = [], 0, []  # `waiting`: the heredocs opened on this line

    def keep(until: int) -> None:
        """Code up to ``until``; the text of the heredocs starts at the end of the line that opened them."""
        nonlocal at
        while waiting and 0 <= (line := raw.find("\n", at, until)):
            out.append(raw[at:line + 1])
            at = line + 1
            for tag, indented in waiting:
                ends = re.compile(("^[ \t]*" if indented else "^") + re.escape(tag) + r"[ \t]*\r?$", re.M).search(raw, at)
                close = ends.end() if ends else len(raw)
                out.append(" " * (close - at))
                at = close
            waiting.clear()
        if at < until:
            out.append(raw[at:until])
            at = until

    scan = 0
    while found := _LITERAL.search(raw, scan):
        if waiting and "\n" in raw[at:found.start()]:
            keep(raw.find("\n", at) + 1)
            scan = at
            continue
        token, start = found.group(), found.start()
        before = raw[max(0, start - 40):start]
        value = bool(_VALUE.search(before)) or bool(re.search(r"[\w)\]?!][ \t]+\Z", before)) and not raw[found.end():found.end() + 1].isspace() and token[0] != "?"
        value = value and not before.endswith("$")
        scan = found.end()
        if token == "=begin" or token == "__END__":
            ends = re.compile(r"^=end\b", re.M).search(raw, scan) if token == "=begin" else None
            end, text = (ends.end() if ends else len(raw)), None
        elif token == "#":
            end, text = (raw.find("\n", scan) + 1 or len(raw) + 1) - 1, None
        elif token.startswith("<<"):
            tag = found["quoted"] or found["tag"]
            indented = token[2] in "~-"
            if not (indented or value and tag[0].isupper()) or not re.search(rf"^[ \t]*{re.escape(tag)}[ \t]*\r?$", raw[scan:], re.M):
                continue
            keep(start)
            out.append('"' + " " * (len(token) - 2) + '"')
            at = scan
            waiting.append((tag, indented))
            continue
        elif token[0] == "?":
            if not value:
                continue
            end, text = scan, True
        elif token[0] in "\"'`":
            if before.endswith("$"):
                continue
            end, text = _string(raw, scan, token, token, token != "'"), True
        elif not value or token == "/" and raw[scan:scan + 1] == "=":
            continue
        else:  # a regular expression or `%w[…]`
            closes = _CLOSER.get(token[-1], token[-1])
            end, text = _string(raw, scan, token[-1], closes, token[1:2] not in ("q", "w", "i", "s")), True
        keep(start)
        if at > start:  # it was inside the text of a heredoc
            scan = at
            continue
        out.append('"' + " " * (end - start - 2) + '"' if text and end - start > 1 else blank(raw[start:end]))
        scan = at = end
    keep(len(raw))
    if at < len(raw):
        out.append(raw[at:])
    return "".join(out)


def read(raw: str) -> Source:
    code = _hidden(raw)
    source = Source(raw, code, paired=PAIRED)
    stack: list[tuple[str, int]] = []
    for found in PAIRED.finditer(code):
        token, at = found.group(), found.start()
        line = code.rfind("\n", 0, at) + 1
        if token in ("}", ")", "]"):
            if stack and _CLOSER.get(stack[-1][0]) == token:
                source.pairs[stack.pop()[1]] = found.end()
        elif re.search(r"\bdef[ \t]+(?:self\.)?\Z", code[line:at]):
            continue  # `def end`
        elif token == "end":
            if stack and stack[-1][0] not in _CLOSER:
                source.pairs[stack.pop()[1]] = found.end()
        elif token in ("if", "unless", "while", "until") and (not _MODIFIED.search(code[line:at]) or not code[line:at].strip() and code[:line].endswith("\\\n")):
            continue
        elif token == "do" and stack and stack[-1][0] in ("while", "until", "for") and "\n" not in code[stack[-1][1]:at]:
            stack[-1] = ("loop", stack[-1][1])
        elif token == "def" and endless(source, at) is not None:
            continue
        else:
            stack.append((token, at))
    return source


def endless(source: Source, at: int) -> int | None:
    """Where the expression of `def fee = 3` starts; None for a method that has an `end`."""
    found = _ENDLESS.match(source.code, at)
    if not found:
        return None
    end = found.end()
    if found["args"]:
        depth = 1
        for mark in re.compile(r"[()]").finditer(source.code, end):
            depth += 1 if mark.group() == "(" else -1
            if not depth:
                end = mark.end()
                break
        else:
            return None
    assigned = re.compile(r"[ \t]*=(?![=~>])\s*").match(source.code, end)
    return assigned.end() if assigned and (found["args"] or source.code[end].isspace()) else None


_STOP = re.compile(rf"[\n;]|[()\[\]{{}}]|{_BLOCK}|(?<![\w.$@:])(?:rescue|and|or|then|else|elsif|ensure|when)\b(?!:)")


def statement(source: Source, at: int) -> int:
    """Where the statement that starts at ``at`` ends: before its `if` or `unless`, after its block."""
    code = source.code
    while found := _STOP.search(code, at):
        if end := source.end(found.start()):
            at = end
        elif found.group() != "\n":
            return found.start()
        else:
            before, after = code[max(0, found.start() - 80):found.start()].rstrip(), re.compile(r"\s*(?:&?\.(?!\.)|&&|\|\|)").match(code, found.end())
            if not after and not before.endswith((",", ".", "\\", "&&", "||", "+", "=", "(", "|", ":")):
                return found.start()
            at = found.end()
    return len(code)

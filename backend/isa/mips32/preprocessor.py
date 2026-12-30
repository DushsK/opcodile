"""What happens to a program before it is assembled: .eqv names and macros are replaced by what they stand for."""
import logging
import re
from dataclasses import dataclass, field

from backend.isa.mips32._table import INSTRUCTIONS
from backend.isa.mips32.dialect import NAME, is_name, is_register, split_arguments

logger = logging.getLogger(__name__)

_EQV_RE = re.compile(rf'^\s*(?:({NAME})\s*:)?[\s,]*\.eqv(?:[\s,]+(.*))?$', re.IGNORECASE)
_EQV_OPERANDS_RE = re.compile(r'^([^\s,]+)\s*,?\s*(.*)$')
_LABEL_RE = re.compile(rf'^\s*({NAME})\s*:\s*(.*)')
_NAME_RE = re.compile(NAME)
# The parts of a line, as MARS takes it apart; what is between them is spaces and commas. A sign is a part, or belongs to
# the number after it: see _tokens
_TOKEN_RE = re.compile(r""""(?:\\.|[^"\\])*(?:"|$)|'(?:\\.[^']*|[^'\\])'|[:()+-]|\.?\d(?:[eE][+-](?=\d)|[^\s,:()+"'-])*|[^\s,:()+"'-]+|'""")
_MNEMONICS = {entry["name"] for entry in INSTRUCTIONS}
_MAX_EQV_ROUNDS = 32
# Far more than a program needs. Names that stand for others twice, or a macro that calls itself twice, grow without end
MAX_MACRO_LINES = 50_000        # that the macro calls of a program put in
MAX_SUBSTITUTED = 100_000       # characters of a line with names or macro arguments put in


class _ExpansionError(Exception):
    """Ends the expansion of a program's macros. Its arguments are those of _add_error."""


@dataclass
class _Macro:
    """A definition between .macro and .end_macro."""
    name: str
    line: dict                                  # the line of the definition
    params: list = field(default_factory=list)
    body: list = field(default_factory=list)    # (line, its text without comment, its tokens) of each line that has any
    labels: set = field(default_factory=set)
    end: int = 0                                # the number of its last line, counted over all files


def in_macro(line_obj):
    """What to add to a message about a line that a macro put in: the line's own place, as the program has only the call there."""
    name, number = line_obj.get('macro') or (None, None)
    return f" (line {number}, in the macro '{name}')" if name else ""


def _tokens(code):
    """[(start, end, text), ...] of the parts of a line without its comment. A sign belongs to the number after it unless a
    name stands before it: -5 is one part, x-5 are three."""
    found = []
    for m in _TOKEN_RE.finditer(code):
        start, end, text = m.start(), m.end(), m.group()
        if found and found[-1][1] == start and found[-1][2] in ('+', '-') and text[0].isdigit() and (
                len(found) == 1 or not is_name(found[-2][2])):
            start, text = found[-1][0], found.pop()[2] + text
        found.append((start, end, text))
    return found


def _label(tokens):
    """The label that a line starts with, or None."""
    return tokens[0][2] if len(tokens) > 1 and tokens[1][2] == ':' and is_name(tokens[0][2]) else None


def _is_parameter(token):
    """Whether a macro's text can only mean a parameter by this: %x, or $x as in SPIM unless that is a register."""
    return len(token) > 1 and (token[0] == '%' or token[0] == '$' and not is_register(token))


def _wrong_count(name, counts, got):
    return f"Macro '{name}' expects {' or '.join(map(str, counts))} argument{'' if counts == [1] else 's'}, got {got}"


def _identifiers(line):
    """(start, end) of each identifier in line, registers ($t0) and directives (.word) included, that is not
    part of a macro parameter (%arg), a number (0x1f), a quoted string or character, or a comment."""
    spans, quote, escaped, i, n = [], None, False, 0, len(line)
    while i < n:
        ch = line[i]
        if quote:
            if escaped: escaped = False
            elif ch == '\\': escaped = True
            elif ch == quote: quote = None
            i += 1
        elif ch in '"\'':
            quote = ch
            i += 1
        elif ch == '#':
            break
        elif not (i and (line[i - 1].isalnum() or line[i - 1] in '_$.%')) and (m := _NAME_RE.match(line, i)):
            spans.append(m.span())
            i = m.end()
        else:
            i += 1
    return spans


def _strip_comment(text):
    """text up to a '#' that is outside quotes."""
    quote, escaped = None, False
    for i, ch in enumerate(text):
        if quote:
            if escaped: escaped = False
            elif ch == '\\': escaped = True
            elif ch == quote: quote = None
        elif ch in '"\'':
            quote = ch
        elif ch == '#':
            return text[:i]
    return text

class MipsPreprocessor:
    def __init__(self):
        self.macros = {}            # %macro definitions by name
        self.definitions = {}       # .macro definitions: (file, name) -> [_Macro, ...]
        self.symbols = {}           # the .eqv names of each file
        self.errors = []

    def _add_error(self, message, line_obj=None):
        error = {"message": message + in_macro(line_obj or {})}
        if line_obj:
            error.update(line=line_obj['line_num'], text=line_obj['text'], file=line_obj['filename'])
        self.errors.append(error)
        logger.error(f"Preprocessor error: {message}")

    def _apply_eqv(self, lines):
        """.eqv NAME value, as in MARS: every later whole-identifier NAME in the same file becomes
        value, outside strings and comments, until no names are left. The .eqv lines become blank."""
        out = []
        for line_obj in lines:
            symbols = self.symbols.setdefault(line_obj['filename'], {})       # each file has its own names
            text = line_obj['text']
            m = _EQV_RE.match(_strip_comment(text))
            if m and (m.group(1) is None or is_name(m.group(1))):
                self._define_eqv((m.group(2) or '').strip(), symbols, line_obj)
                out.append({**line_obj, 'text': ''})
                continue
            if symbols:
                text = self._substitute(text, symbols, line_obj)
            out.append({**line_obj, 'text': text})
        return out

    def _define_eqv(self, operands, symbols, line_obj):
        m = _EQV_OPERANDS_RE.match(operands)
        if not operands or not m or not m.group(2).strip():
            self._add_error(".eqv needs a name and a value, as in '.eqv SIZE 10'", line_obj)
            return
        name, value = m.group(1), m.group(2).strip()
        if name.lower() in _MNEMONICS:
            self._add_error(f"'{name}' is an instruction, so it cannot be a name in .eqv", line_obj)
            return
        if not is_name(name):
            self._add_error(f"'{name}' cannot be a name in .eqv: use letters, digits, _, . and $, and no register or directive", line_obj)
            return
        if any(value[s:e] == name for s, e in _identifiers(value)):
            self._add_error(f"Cannot substitute {name} for itself in .eqv directive", line_obj)
        elif name in symbols and symbols[name] != value:
            self._add_error(f'"{name}" is already defined', line_obj)
        else:
            symbols[name] = value

    def _substitute(self, text, symbols, line_obj):
        for _ in range(_MAX_EQV_ROUNDS):
            spans = [(s, e) for s, e in _identifiers(text) if text[s:e] in symbols]
            if not spans:
                return text
            if len(text) + sum(len(symbols[text[s:e]]) for s, e in spans) > MAX_SUBSTITUTED:
                self._add_error(f"The .eqv names on this line stand for more than {MAX_SUBSTITUTED} characters", line_obj)
                return text
            pieces, end = [], 0
            for s, e in spans:
                pieces += text[end:s], symbols[text[s:e]]
                end = e
            text = "".join(pieces) + text[end:]
        self._add_error("The .eqv names on this line refer to each other without end", line_obj)
        return text

    def preprocess(self, files: list[dict]) -> list[dict]:
        """
        Takes a list of files [{'filename': '...', 'content': '...'}, ...]
        Returns a list of dictionaries representing the merged assembly with macros expanded:
        [{'filename': 'main.s', 'line_num': 5, 'text': 'add $t0, $t1, $t2'}, ...]
        """
        self.macros, self.definitions, self.symbols, self.errors = {}, {}, {}, []

        merged_lines = []
        for file in files:
            filename = file.get('filename', 'unknown.s')
            content = file.get('content', '')
            for i, line in enumerate(content.splitlines()):
                merged_lines.append({
                    'filename': filename,
                    'line_num': i + 1,
                    'text': line
                })
        merged_lines = self._take_definitions(self._apply_eqv(merged_lines))

        # What is left has the %macro definitions
        processed_lines = []
        in_macro_def = False
        current_macro_name = ""
        current_macro_line = None
        current_macro_args = []
        current_macro_body = []
        
        macro_def_re = re.compile(r'^\s*%macro\s+([a-zA-Z_]\w*)\s*(?:\((.*?)\))?\s*$')
        macro_end_re = re.compile(r'^\s*%end_macro\s*$')
        
        for order, line_obj in merged_lines:
            line_text = line_obj['text']
            code = _strip_comment(line_text)
            if not in_macro_def:
                match = macro_def_re.match(code)
                if match:
                    in_macro_def = True
                    current_macro_name = match.group(1)
                    current_macro_line = line_obj
                    args_str = match.group(2)
                    if args_str:
                        current_macro_args = [arg.strip() for arg in args_str.split(',')]
                    else:
                        current_macro_args = []
                    current_macro_body = []
                else:
                    processed_lines.append((order, line_obj))
            else:
                if macro_end_re.match(code):
                    in_macro_def = False
                    self.macros[current_macro_name] = {
                        "args": current_macro_args,
                        "body": current_macro_body
                    }
                else:
                    current_macro_body.append(line_obj)
                    
        if in_macro_def:
            self._add_error(f"Unclosed macro definition for '{current_macro_name}'", current_macro_line)
            
        if self.errors:
            return []

        if not self.macros and not self.definitions:
            return [line_obj for _, line_obj in processed_lines]
        self._macro_lines = self._calls = 0
        try:
            return [line for order, line_obj in processed_lines for line in self._expand(line_obj, order)]
        except _ExpansionError as e:
            self._add_error(*e.args)
            return []

    def _take_definitions(self, lines):
        """Takes the .macro definitions out. Returns (number, line) of the lines that are left, counted over all files."""
        out, macro, inner = [], None, 0
        for order, line_obj in enumerate(lines):
            if macro and line_obj['filename'] != macro.line['filename']:
                self._add_error(f"Unclosed macro definition for '{macro.name}'", macro.line)
                macro = None
            code = _strip_comment(line_obj['text'])
            tokens = _tokens(code)
            label = _label(tokens)
            words = [text for _, _, text in tokens[2 if label else 0:]]
            directive = words[0].lower() if words else ""
            if directive == '.macro':
                if macro:
                    inner += 1
                    self._add_error(f"A macro cannot be defined inside another one, and '{macro.name}' has no .end_macro before this line", line_obj)
                    continue
                if label:
                    out.append((order, {**line_obj, 'text': label + ':'}))
                macro, inner = self._define(words[1:], line_obj), 0
            elif directive == '.end_macro':
                if len(words) > 1:
                    self._add_error(f".end_macro takes nothing after it, not '{words[1]}'", line_obj)
                if inner:
                    inner -= 1
                elif macro:
                    if label:
                        macro.labels.add(label)
                        macro.body.append((line_obj, code[:tokens[1][1]], tokens[:2]))
                    macro.end = order
                    self.definitions.setdefault((macro.line['filename'], macro.name), []).append(macro)
                    macro = None
                else:
                    self._add_error(".end_macro has no .macro before it", line_obj)
            elif macro:
                if tokens:
                    macro.body.append((line_obj, code, tokens))
                    if label:
                        macro.labels.add(label)
            else:
                out.append((order, line_obj))
        if macro:
            self._add_error(f"Unclosed macro definition for '{macro.name}'", macro.line)
        return out

    def _define(self, words, line_obj):
        """The _Macro of a .macro line, without its body."""
        name, params = words[0] if words else "", [word for word in words[1:] if word not in ('(', ')')]
        if not name:
            self._add_error(".macro needs a name, as in '.macro print_int (%x)'", line_obj)
        elif name.lower() in _MNEMONICS:
            self._add_error(f"'{name}' is an instruction, so it cannot be the name of a macro", line_obj)
        elif not is_name(name):
            self._add_error(f"'{name}' cannot be the name of a macro: use letters, digits, _, . and $, and no register or directive", line_obj)
        for i, param in enumerate(params):
            if not _is_parameter(param):
                self._add_error(f"'{param}' cannot be a parameter of a macro: its name has to start with %, as in %x", line_obj)
            elif param in params[:i]:
                self._add_error(f"The macro '{name}' has two parameters called '{param}'", line_obj)
        return _Macro(name, line_obj, params)

    def _expand(self, line_obj, now, depth=0):
        """The lines that a line stands for: itself, or what the macro that it calls puts in. now is the number of the line
        of the program that led here: only the macros defined before it exist."""
        code = _strip_comment(line_obj['text'])
        tokens = _tokens(code)
        if not tokens:
            return [line_obj]
        label = _label(tokens)
        call = tokens[2:] if label else tokens
        if not call:
            return [line_obj]
        name = call[0][2]
        # A line of a %macro may be in another file than its call. The file it was written in goes first
        files = line_obj.get('home', line_obj['filename']), line_obj['filename']
        if definitions := self.definitions.get((files[0], name)) or self.definitions.get((files[1], name)):
            args = [text for _, _, text in call[1:]]
            if len(args) > 1 and args[0] == '(' and args[-1] == ')':
                args = args[1:-1]
            macro = self._called(definitions, name, args, now, line_obj)
            body = macro and self._body(macro, args, line_obj)
        else:
            body = self._percent_body(code[call[0][0]:], line_obj)
            if body is None:            # no call
                return [line_obj]
        before = [{**line_obj, 'text': label + ':'}] if label else []
        if not body:
            return before
        if depth > 100:
            raise _ExpansionError("Maximum macro recursion depth exceeded.", line_obj)
        return before + [line for inner in body for line in self._expand(inner, now, depth + 1)]

    def _called(self, definitions, name, args, now, line_obj):
        """The .macro definition that a call means, the latest one with as many parameters, or None after adding an error."""
        known = [macro for macro in definitions if macro.end < now]
        fitting = [macro for macro in known if len(macro.params) == len(args)]
        if fitting:
            return fitting[-1]
        if known:
            self._add_error(_wrong_count(name, sorted({len(macro.params) for macro in known}), len(args)), line_obj)
        else:
            self._add_error(f"The macro '{name}' is used before its definition on line {definitions[0].line['line_num']}", line_obj)
        return None

    def _count(self, lines, line_obj):
        self._macro_lines += lines
        if self._macro_lines > MAX_MACRO_LINES:
            raise _ExpansionError(f"The macros of this program expand to more than {MAX_MACRO_LINES} lines", line_obj)

    def _body(self, macro, args, line_obj):
        """The lines that a call of a .macro definition puts in. Its labels get a name of their own in each call."""
        self._count(len(macro.body), line_obj)
        meaning = {label: f"{label}_M{self._calls}" for label in macro.labels}
        meaning.update(zip(macro.params, args))
        self._calls += 1
        body = []
        for source, code, tokens in macro.body:
            pieces, end, unknown = [], 0, False
            called = tokens[2 if _label(tokens) else 0:][:1]
            for start, stop, text in tokens:
                if text in meaning:
                    pieces += code[end:start], meaning[text]
                    end = stop
                elif _is_parameter(text) and not ((start, stop, text) in called and text[1:] in self.macros):     # %name() calls a %macro
                    unknown = True
                    message = f"The macro '{macro.name}' has no parameter '{text}'"
                    if not any(e["message"] == message for e in self.errors):
                        self._add_error(message, source)
            if unknown:
                continue
            # An .eqv may stand after the macro that uses its name
            text = self._substitute("".join(pieces) + code[end:], self.symbols[source['filename']], line_obj)
            if len(text) > MAX_SUBSTITUTED:
                raise _ExpansionError(f"The arguments of macro '{macro.name}' grow to more than {MAX_SUBSTITUTED} characters", line_obj)
            body.append(self._put_in(text, macro.name, source, line_obj))
        return body

    @staticmethod
    def _put_in(text, name, source, line_obj):
        """A line of a macro. It has the place of the call, so that an error or a breakpoint is where the program calls it."""
        return {'filename': line_obj['filename'], 'line_num': line_obj['line_num'], 'text': text,
                'macro': (name, source['line_num']), 'home': source['filename']}

    def _percent_body(self, code, line_obj):
        """The lines that a call of a %macro puts in, [] after an error, or None if this is no such call."""
        call = re.match(r'^%?([a-zA-Z_]\w*)\s*(?:\((.*?)\)|(.*))?$', code.strip())
        if not call or call[1] not in self.macros:
            return None
        name, args = call[1], split_arguments(call[2] if call[2] is not None else call[3] or "")
        macro = self.macros[name]
        if len(args) != len(macro["args"]):
            self._add_error(_wrong_count(name, [len(macro['args'])], len(args)), line_obj)
            return []
        self._count(len(macro["body"]), line_obj)
        arg_map = dict(zip(macro["args"], args))
        # Whole names: a parameter n is no part of the label done.n, but it is of the register $n
        names = re.compile(r'(?<![\w.])(?:' + '|'.join(map(re.escape, arg_map)) + r')(?![\w.$])') if arg_map else None
        body = []
        for source in macro["body"]:
            text = names.sub(lambda m: arg_map[m.group()], source['text']) if names else source['text']
            if len(text) > MAX_SUBSTITUTED:
                raise _ExpansionError(f"The arguments of macro '{name}' grow to more than {MAX_SUBSTITUTED} characters", line_obj)
            body.append(self._put_in(text, name, source, line_obj))
        return body

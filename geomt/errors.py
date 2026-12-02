from __future__ import annotations
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Span:
    file: str
    line: int
    col: int          
    end: int = 0      
    end_line: int = 0  

    def __str__(self):
        return f"{self.file}:{self.line}:{self.col}"

    @property
    def multiline(self):
        return self.end_line > self.line


@dataclass
class Diagnostic:
    severity: str                 
    code: str                     
    message: str
    span: Span | None = None
    notes: list = field(default_factory=list)


class ParseError(Exception):
    def __init__(self, code, message, span, notes=()):
        super().__init__(message)
        self.code, self.message, self.span, self.notes = code, message, span, list(notes)


class Diagnostics:
    def __init__(self):
        self.items: list[Diagnostic] = []
        self._seen = set()

    def add(self, severity, code, message, span=None, notes=()):
        key = (severity, code, message, span)
        if key in self._seen:
            return
        self._seen.add(key)
        self.items.append(Diagnostic(severity, code, message, span, list(notes)))

    def error(self, code, message, span=None, notes=()):
        self.add("error", code, message, span, notes)

    def warning(self, code, message, span=None, notes=()):
        self.add("warning", code, message, span, notes)

    def info(self, code, message, span=None, notes=()):
        self.add("info", code, message, span, notes)

    def from_parse_error(self, e: ParseError):
        self.error(e.code, e.message, e.span, e.notes)

    @property
    def errors(self):
        return [d for d in self.items if d.severity == "error"]

    @property
    def warnings(self):
        return [d for d in self.items if d.severity == "warning"]

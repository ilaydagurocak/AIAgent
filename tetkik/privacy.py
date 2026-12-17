"""Pseudonymization of natural persons before anything reaches the model.

Company and institution names stay visible because they carry the business
context an investigator needs (employer, notary, fuel distributor) and are
not personal data about a natural person. Every natural person, including
the customer, is replaced with a stable token. The mapping stays on the
bank side (it is written next to the run, never sent to the model), so an
authorised analyst can unmask a report in the console.
"""

from __future__ import annotations

import re

from .screening import normalize

SUBJECT = "MÜŞTERİ"


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


class Pseudonymizer:
    def __init__(self, subject_name: str, subject_is_person: bool):
        self.subject_name = subject_name
        self.subject_is_person = subject_is_person
        self._fwd: dict[str, str] = {}
        if subject_is_person:
            self._fwd[subject_name] = SUBJECT
        self._norm: dict[str, str] = {normalize(subject_name): SUBJECT} if subject_is_person else {}
        self._pattern: re.Pattern | None = None

    def is_subject(self, name: str) -> bool:
        return normalize(name) == normalize(self.subject_name)

    def name(self, real: str, cp_type: str = "person") -> str:
        if cp_type != "person":
            return real
        key = normalize(real)
        token = self._norm.get(key)
        if token is None:
            token = f"KİŞİ-{sum(1 for t in self._norm.values() if t != SUBJECT) + 1:03d}"
            self._norm[key] = token
            self._pattern = None
        self._fwd.setdefault(real, token)
        return token

    def text(self, s: str) -> str:
        """Replace every known person name inside free text (descriptions)."""
        if not s or not self._fwd:
            return s
        if self._pattern is None:
            variants = {}
            for real, tok in self._fwd.items():
                for v in (real, tr_upper(real), real.upper()):
                    variants[v] = tok
            self._variants = variants
            self._pattern = re.compile("|".join(re.escape(v) for v in sorted(variants, key=len, reverse=True)))
        return self._pattern.sub(lambda m: self._variants[m.group(0)], s)

    def mapping(self) -> dict[str, str]:
        """token -> real name. Stays on the bank side."""
        return {tok: real for real, tok in self._fwd.items()}

    @staticmethod
    def unmask(text: str, mapping: dict[str, str]) -> str:
        for tok in sorted(mapping, key=len, reverse=True):
            text = text.replace(tok, mapping[tok])
        return text


class NoMasking(Pseudonymizer):
    """Used only for tests and for on-prem models that are allowed to see names."""

    def name(self, real: str, cp_type: str = "person") -> str:
        return real

    def text(self, s: str) -> str:
        return s

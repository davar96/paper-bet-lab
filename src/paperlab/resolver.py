from __future__ import annotations

from rapidfuzz import fuzz, process

from .names import normalize_name


def _combined_score(left: str, right: str, **_: object) -> float:
    return max(fuzz.WRatio(left, right), fuzz.token_set_ratio(left, right))


class NameResolver:
    def __init__(
        self,
        names: set[str] | list[str],
        *,
        threshold: int = 86,
        extra_aliases: dict[str, str] | None = None,
        team_aliases: bool = True,
    ) -> None:
        self.threshold = threshold
        self.names = sorted({name for name in names if name})
        self.aliases: dict[str, str] = {}
        for name in self.names:
            self._add(normalize_name(name), name)
            if not team_aliases:
                continue
            parts = name.split()
            if len(parts) < 2:
                continue
            location = normalize_name(" ".join(parts[:-1]))
            nickname = normalize_name(parts[-1])
            for count in range(1, len(parts)):
                self._add(normalize_name(" ".join(parts[:count])), name)
            self._add(nickname, name)
            self._add(f"{location} {nickname[0]}", name)
        for alias, name in (extra_aliases or {}).items():
            if name in self.names:
                self._add(normalize_name(alias), name)
        self._dedupe_ambiguous()

    def _add(self, alias: str, name: str) -> None:
        if not alias:
            return
        self.aliases.setdefault(alias, name)
        if self.aliases[alias] != name:
            self.aliases[alias] = ""

    def _dedupe_ambiguous(self) -> None:
        self.aliases = {
            alias: name for alias, name in self.aliases.items() if name
        }

    def resolve(self, name: str) -> str | None:
        normalized = normalize_name(name)
        if not normalized:
            return None
        direct = self.aliases.get(normalized)
        if direct:
            return direct
        matches = process.extract(
            normalized,
            self.aliases.keys(),
            scorer=_combined_score,
            limit=2,
            score_cutoff=self.threshold,
        )
        if not matches:
            return None
        best_name = self.aliases.get(matches[0][0])
        if len(matches) > 1:
            second_name = self.aliases.get(matches[1][0])
            if (
                second_name
                and second_name != best_name
                and matches[0][1] - matches[1][1] < 3.0
            ):
                return None
        return best_name

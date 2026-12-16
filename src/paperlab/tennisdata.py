from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx
import pandas as pd
from rapidfuzz import process as fuzz_process

from .config import AppContext
from .names import normalize_name


_LINK_RE = re.compile(r'href="([^"]+)"', re.IGNORECASE)


class NameResolver:
    def __init__(self, canonical_names: set[str], threshold: int = 88) -> None:
        self.threshold = threshold
        self.names = sorted(name for name in canonical_names if name)
        self.normalized = {normalize_name(name): name for name in self.names}
        self.suffix_index: dict[str, list[str]] = {}
        for name in self.names:
            parts = name.split()
            if len(parts) < 2:
                continue
            suffix = normalize_name(" ".join(parts[1:]))
            self.suffix_index.setdefault(suffix, []).append(name)

    @staticmethod
    def _parse_abbrev(name: str) -> tuple[str, str] | None:
        cleaned = (name or "").replace(".", " ").strip()
        parts = cleaned.split()
        if len(parts) < 2:
            return None
        initial = parts[-1][0].lower()
        suffix = " ".join(parts[:-1])
        return normalize_name(suffix), initial

    def resolve(self, name: str) -> str | None:
        normalized = normalize_name(name)
        if not normalized:
            return None
        if normalized in self.normalized:
            return self.normalized[normalized]
        parsed = self._parse_abbrev(name)
        if parsed:
            suffix, initial = parsed
            candidates = self.suffix_index.get(suffix) or []
            if len(candidates) == 1:
                return candidates[0]
            matching = [
                candidate
                for candidate in candidates
                if candidate.split()[0][0].lower() == initial
            ]
            if len(matching) == 1:
                return matching[0]
            if matching:
                return sorted(matching, key=len)[0]
        match = fuzz_process.extractOne(
            normalized,
            self.normalized.keys(),
            score_cutoff=self.threshold,
        )
        if match is not None:
            return self.normalized[match[0]]
        return None


def _fresh(path: Path, max_age_hours: float) -> bool:
    if not path.exists() or path.stat().st_size <= 0:
        return False
    age = datetime.now().timestamp() - path.stat().st_mtime
    return age <= max_age_hours * 3600


def download_tennisdata(
    ctx: AppContext,
    force: bool = False,
    max_age_hours: float = 12.0,
    years: list[int] | None = None,
) -> list[Path]:
    """Cache the tennis-data.co.uk workbook for each requested year and tour.

    ``years`` defaults to ``ctx.config.data.tennisdata_years``; the config list
    keeps its "results source for recent seasons" meaning, so backfills for the
    odds archive pass an explicit range instead of widening it.
    """
    target_dir = ctx.raw_dir / "tennisdata"
    target_dir.mkdir(parents=True, exist_ok=True)
    if years is None:
        years = ctx.config.data.tennisdata_years
    with httpx.Client(
        timeout=60.0,
        follow_redirects=True,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
            )
        },
    ) as client:
        try:
            page = client.get(ctx.config.data.tennisdata_url)
            page.raise_for_status()
        except Exception as error:  # noqa: BLE001 - keep cached files usable
            print(f"skip tennis-data index: {error}")
            return []
        links = _LINK_RE.findall(page.text)
        downloaded: list[Path] = []
        for year in years:
            for tour in ctx.config.tennis.tours:
                marker = f"/{year}w/" if tour == "wta" else f"/{year}/"
                href = next(
                    (
                        link
                        for link in links
                        if marker in link and link.lower().endswith(".xlsx")
                    ),
                    None,
                )
                if href is None:
                    print(f"skip tennis-data {tour} {year}: link not found")
                    continue
                path = target_dir / f"{tour}_{year}.xlsx"
                if not force and _fresh(path, max_age_hours):
                    downloaded.append(path)
                    continue
                response = client.get(urljoin(ctx.config.data.tennisdata_url, href))
                if response.status_code != 200:
                    print(
                        f"skip tennis-data {tour} {year}: HTTP {response.status_code}"
                    )
                    continue
                path.write_bytes(response.content)
                downloaded.append(path)
    return downloaded


def load_tennisdata(
    ctx: AppContext,
    canonical_names: set[str],
) -> pd.DataFrame:
    resolver = NameResolver(canonical_names)
    frames: list[pd.DataFrame] = []
    for path in sorted((ctx.raw_dir / "tennisdata").glob("*.xlsx")):
        tour = path.name.split("_", 1)[0]
        year = int(path.stem.split("_")[-1])
        frame = pd.read_excel(path)
        if frame.empty:
            continue
        frame = frame.rename(
            columns={
                "Date": "date",
                "Tournament": "tourney_name",
                "Surface": "surface",
                "Round": "round",
                "Best of": "best_of",
                "Winner": "winner_raw",
                "Loser": "loser_raw",
                "WRank": "winner_rank",
                "LRank": "loser_rank",
                "PSW": "psw",
                "PSL": "psl",
                "B365W": "b365w",
                "B365L": "b365l",
                "AvgW": "avgw",
                "AvgL": "avgl",
                "Comment": "comment",
            }
        )
        needed = {"date", "winner_raw", "loser_raw", "surface"}
        if not needed.issubset(frame.columns):
            print(f"skip tennis-data {path.name}: missing columns")
            continue
        if "comment" in frame.columns:
            frame = frame[frame["comment"] == "Completed"].copy()
        frame["surface"] = frame["surface"].astype(str).str.strip()
        frame = frame[frame["surface"].isin(["Hard", "Clay", "Grass"])]
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame = frame.dropna(subset=["date", "winner_raw", "loser_raw"])
        frame["winner_name"] = frame["winner_raw"].map(resolver.resolve)
        frame["loser_name"] = frame["loser_raw"].map(resolver.resolve)
        unresolved = int(
            frame["winner_name"].isna().sum() + frame["loser_name"].isna().sum()
        )
        frame = frame.dropna(subset=["winner_name", "loser_name"])
        frame["tour"] = tour
        frame["year"] = year
        empty = pd.Series(float("nan"), index=frame.index)
        avg_w = frame["avgw"] if "avgw" in frame.columns else empty
        avg_l = frame["avgl"] if "avgl" in frame.columns else empty
        frame["odds_w"] = (
            frame["psw"].fillna(avg_w) if "psw" in frame.columns else avg_w
        )
        frame["odds_l"] = (
            frame["psl"].fillna(avg_l) if "psl" in frame.columns else avg_l
        )
        frame["match_num"] = 0
        frame["tourney_id"] = (
            frame["tourney_name"].astype(str) + "_" + frame["date"].astype(str)
        )
        frames.append(
            frame[
                [
                    "date",
                    "tour",
                    "tourney_name",
                    "surface",
                    "round",
                    "best_of",
                    "winner_name",
                    "loser_name",
                    "winner_rank",
                    "loser_rank",
                    "odds_w",
                    "odds_l",
                    "match_num",
                    "tourney_id",
                ]
            ]
        )
        print(
            f"tennis-data {tour} {year}: rows={len(frame)} unresolved={unresolved}"
        )
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)

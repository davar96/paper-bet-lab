from __future__ import annotations

import httpx
import pytest

from paperlab import tennisdata
from paperlab.config import AppContext
from paperlab.tennisdata import NameResolver, download_tennisdata

INDEX_URL = "https://tennis-data.co.uk/data.php"
HOST = "https://tennis-data.co.uk/"

INDEX_HTML = """
<a href="tajny/2014/2014.xlsx">ATP 2014</a>
<a href="tajny/2015/2015.xlsx">ATP 2015</a>
<a href="tajny/2026/2026.xlsx">ATP 2026</a>
<a href="tajny/2014w/2014.xlsx">WTA 2014</a>
<a href="tajny/2026w/2026.xlsx">WTA 2026</a>
<a href="tajny/2013/2013.xls">ATP 2013 (legacy format)</a>
"""

FILES = {
    "tajny/2014/2014.xlsx": b"atp-2014",
    "tajny/2015/2015.xlsx": b"atp-2015",
    "tajny/2026/2026.xlsx": b"atp-2026",
    "tajny/2014w/2014.xlsx": b"wta-2014",
    "tajny/2026w/2026.xlsx": b"wta-2026",
}


def _fake_http(monkeypatch: pytest.MonkeyPatch, requests: list[str]) -> None:
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requests.append(url)
        if url == INDEX_URL:
            return httpx.Response(200, text=INDEX_HTML)
        for href, content in FILES.items():
            if url == HOST + href:
                return httpx.Response(200, content=content)
        return httpx.Response(404)

    def fake_client(**_: object) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(tennisdata.httpx, "Client", fake_client)


def test_download_uses_explicit_years(
    ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[str] = []
    _fake_http(monkeypatch, requests)
    paths = download_tennisdata(ctx, force=True, years=[2014])

    assert sorted(path.name for path in paths) == ["atp_2014.xlsx", "wta_2014.xlsx"]
    assert (ctx.raw_dir / "tennisdata" / "atp_2014.xlsx").read_bytes() == b"atp-2014"
    assert not (ctx.raw_dir / "tennisdata" / "atp_2015.xlsx").exists()
    assert not (ctx.raw_dir / "tennisdata" / "atp_2026.xlsx").exists()
    assert HOST + "tajny/2015/2015.xlsx" not in requests


def test_download_defaults_to_config_years(
    ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[str] = []
    _fake_http(monkeypatch, requests)
    assert ctx.config.data.tennisdata_years == [2026]

    paths = download_tennisdata(ctx, force=True, years=[2014])
    assert len(paths) == 2

    paths = download_tennisdata(ctx, force=True)
    assert sorted(path.name for path in paths) == ["atp_2026.xlsx", "wta_2026.xlsx"]


def test_download_reuses_fresh_files(
    ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[str] = []
    _fake_http(monkeypatch, requests)
    first = download_tennisdata(ctx, years=[2014])
    second = download_tennisdata(ctx, years=[2014])

    assert [path.name for path in first] == [path.name for path in second]
    downloads = [url for url in requests if url.endswith(".xlsx")]
    assert sorted(downloads) == [
        HOST + "tajny/2014/2014.xlsx",
        HOST + "tajny/2014w/2014.xlsx",
    ]


def test_download_skips_legacy_xls_links(
    ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[str] = []
    _fake_http(monkeypatch, requests)
    paths = download_tennisdata(ctx, force=True, years=[2013])
    assert paths == []
    assert not (ctx.raw_dir / "tennisdata" / "atp_2013.xls").exists()


def test_resolve_abbreviated_names() -> None:
    resolver = NameResolver(
        {
            "Frances Tiafoe",
            "Camilo Ugo Carabelli",
            "Alex de Minaur",
            "Roberto Bautista Agut",
        }
    )
    assert resolver.resolve("Tiafoe F.") == "Frances Tiafoe"
    assert resolver.resolve("Ugo Carabelli C.") == "Camilo Ugo Carabelli"
    assert resolver.resolve("de Minaur A.") == "Alex de Minaur"
    assert resolver.resolve("Bautista Agut R.") == "Roberto Bautista Agut"


def test_resolve_abbreviated_pair_with_shared_surname() -> None:
    resolver = NameResolver(
        {"Jannik Sinner", "Novak Djokovic", "Alexander Zverev", "Mischa Zverev"}
    )
    winner = resolver.resolve("Sinner J.")
    loser = resolver.resolve("Djokovic N.")
    assert (winner, loser) == ("Jannik Sinner", "Novak Djokovic")
    assert resolver.resolve("Zverev A.") == "Alexander Zverev"
    assert resolver.resolve("Zverev M.") == "Mischa Zverev"


def test_resolve_full_name() -> None:
    resolver = NameResolver({"Jannik Sinner"})
    assert resolver.resolve("Jannik Sinner") == "Jannik Sinner"
    assert resolver.resolve("Unknown Player") is None

from __future__ import annotations

from paperlab.tennisdata import NameResolver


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


def test_resolve_full_name() -> None:
    resolver = NameResolver({"Jannik Sinner"})
    assert resolver.resolve("Jannik Sinner") == "Jannik Sinner"
    assert resolver.resolve("Unknown Player") is None

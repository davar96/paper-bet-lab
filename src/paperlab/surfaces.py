from __future__ import annotations


_GRASS = {
    "wimbledon",
    "halle",
    "queens",
    "queen's",
    "eastbourne",
    "newport",
    "mallorca",
    "stuttgart",
    "s-hertogenbosch",
    "rosmalen",
    "ilkley",
    "nottingham",
    "birmingham",
}

_CLAY = {
    "roland garros",
    "french open",
    "monte carlo",
    "monte-carlo",
    "madrid",
    "rome",
    "italian open",
    "barcelona",
    "hamburg",
    "munich",
    "rio",
    "buenos aires",
    "santiago",
    "cordoba",
    "marrakech",
    "houston",
    "estoril",
    "bucharest",
    "kitzbuhel",
    "umag",
    "gstaad",
    "bastad",
    "palermo",
    "prague",
    "warsaw",
    "charleston",
    "strasbourg",
    "rabat",
    "bogota",
    "sao paulo",
    "guadalajara",
}

_HARD = {
    "australian open",
    "us open",
    "indian wells",
    "miami",
    "canada",
    "canadian open",
    "toronto",
    "montreal",
    "cincinnati",
    "shanghai",
    "paris masters",
    "atp finals",
    "dubai",
    "doha",
    "acapulco",
    "washington",
    "china open",
    "beijing",
    "japan open",
    "tokyo",
    "vienna",
    "basel",
    "rotterdam",
    "marseille",
    "montpellier",
    "metz",
    "antwerp",
    "stockholm",
    "sofia",
    "dallas",
    "delray beach",
    "los cabos",
    "adelaide",
    "brisbane",
    "auckland",
    "hong kong",
    "seoul",
    "wuhan",
    "ningbo",
    "guangzhou",
    "osaka",
    "linz",
    "ostrava",
    "lyon",
    "almaty",
    "astana",
    "tel aviv",
    "florence",
    "naples",
    "gijon",
    "seoul",
    "zhuhai",
}


def infer_surface(tournament: str | None) -> str | None:
    if not tournament:
        return None
    text = tournament.lower().strip()
    for keyword in _GRASS:
        if keyword in text:
            return "Grass"
    for keyword in _CLAY:
        if keyword in text:
            return "Clay"
    for keyword in _HARD:
        if keyword in text:
            return "Hard"
    return None

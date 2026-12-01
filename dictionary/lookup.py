from hashlib import sha256

from dictionary.rules import normalize


def lookup_digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


def lookup_entries(kind, record_id, values):
    if kind == "terms":
        groups = {
            "term_name": [normalize(values["name"])],
            "term_physical": [values["physical_name"]],
            "term_physical_normalized": [normalize(values["physical_name"])],
            "term_synonym": map(normalize, values["synonyms"]),
        }
    elif kind == "words":
        groups = {
            "word_name": [normalize(values["name"]).replace(" ", "")],
            "word_forbidden": [normalize(alias).replace(" ", "") for alias in values["forbidden_aliases"] if normalize(alias)],
        }
    else:
        return []
    return [
        {"kind": group, "digest": lookup_digest(value), "record_id": record_id,
         "value": value if kind == "words" else None}
        for group, names in groups.items() for value in dict.fromkeys(names)
    ]

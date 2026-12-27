"""Match provider metadata before opening any remote video or caption."""
import re

from services import require

CODES = {
    "en": "en eng english 🇬🇧 🇺🇸", "pt": "pt por portuguese português portugues 🇧🇷 🇵🇹",
    "es": "es spa spanish español latino 🇪🇸 🇲🇽", "fr": "fr fra fre french français 🇫🇷",
    "de": "de deu ger german deutsch 🇩🇪", "it": "it ita italian italiano 🇮🇹",
    "ja": "ja jpn japanese 日本語 🇯🇵", "ko": "ko kor korean 🇰🇷",
    "zh": "zh chi zho chinese mandarin 🇨🇳", "hi": "hi hin hindi 🇮🇳",
    "ru": "ru rus russian 🇷🇺", "ar": "ar ara arabic", "ta": "ta tam tamil", "te": "te tel telugu"
}
ALIASES = {a: code for code, names in CODES.items() for a in names.split()}
LANG = r"(?<!\w)(" + "|".join(ALIASES) + r")(?:[-_]br)?(?!\w)"
MODE = r"\b(sub(?:bed|s|titles?|titled)?|dub(?:bed|s)?|audio)\b"
SEP = r"[\s:·._\[\]()-]{0,8}"


def preferences(store):
    return store.all("preferences").get("languages", dict(sub="en", dub="en"))


def save(store, body):
    require(set(body) == {"sub", "dub"} and all(isinstance(v, str) and (v in CODES or v == "off")
            for v in body.values()) and set(body.values()) != {"off"}, "Choose a subtitle or audio language.")
    store.put("preferences", "languages", body)
    return body


def provider(row):
    match = re.search(r" · ([A-Z]{2})$", row["name"])
    return match[1].lower() if match else None


def select(text, captions, prefs, source=None):
    text = text.casefold()
    tracks = tuple(c for c in captions if ALIASES.get(c[1]) == prefs["sub"])
    modes = {"sub": {"pt"} if re.search(r"\blegendad[oa]s?\b", text) else set(),
             "dub": {"pt"} if re.search(r"\bdublad[oa]s?\b", text) else set()}
    # Bind each language to its own tag, including mixed "Japanese audio / English sub".
    def bind(match):
        lang, mode = match.groups()
        if mode in ALIASES:
            mode, lang = lang, mode
        modes["sub" if mode.startswith("sub") else "dub"].add(ALIASES[lang])
        return " / "
    rest = re.sub(LANG + SEP + MODE, bind, text)
    rest = re.sub(MODE + SEP + LANG, bind, rest)
    remaining = {ALIASES[a] for a in re.findall(LANG, rest)}
    if not remaining and source:
        remaining.add(source)
    if len(remaining) == 1:
        tags = re.findall(MODE, rest)
        for tag in tags:
            modes["sub" if tag.startswith("sub") else "dub"].update(remaining)
        if not tags and not any(modes.values()):
            modes["dub"].update(remaining)
    if tracks:
        modes["sub"].add(prefs["sub"])
    matched = [k for k in modes if prefs[k] in modes[k]]
    if not matched:
        return None
    codes = list(dict.fromkeys(prefs[k] for k in matched))
    suffix = "" if codes == ["en"] else " · " + "/".join(c.upper() for c in codes)
    return " + ".join(k.title() for k in matched) + suffix, tracks

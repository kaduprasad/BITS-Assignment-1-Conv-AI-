"""Rule-based NLU: intent classification and slot extraction for survey dialogue.

Deterministic by design: no model weights or API keys, so every result is reproducible offline.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from .catalogue import Catalogue

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}
MONTHS.update({name[:3]: num for name, num in list(MONTHS.items())})
MONTHS["sept"] = 9
MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))

WORD_NUMBERS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
                "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
                "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100}
ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
            "fifth": 5, "5th": 5}

REPORT_SLOTS = ("species_id", "site_id", "observed_on", "observed_time", "count", "observer_id", "evidence", "lat")

INTENT_PATTERNS: dict[str, list[str]] = {
    "greet": [r"^\s*(hi|hello|hey|hiya|namaste|good (morning|afternoon|evening))\b"],
    "goodbye": [r"\b(bye|goodbye|see you|that'?s all|quit|exit)\b"],
    "help": [r"\bhelp\b", r"what can you do", r"how (do|does) (this|it|you) work", r"\bmenu\b",
             r"what (do|can) (i|you)"],
    "cancel": [r"^\s*(cancel|stop|abort|never ?mind|forget (it|that)|start over)\b"],
    "report_sighting": [r"\b(report|log|record|submit|add|enter)\b", r"\b(saw|spotted|observed|seen|counted|found|sighted)\b",
                        r"\bnew (sighting|observation)\b", r"\b(another|one more)\b"],
    "verify_sighting": [r"\b(verify|validate|check|re-?check|assess|plausible|valid)\b"],
    "check_duplicates": [r"\bduplicat\w*", r"\bdouble[- ]?count\w*"],
    "list_sightings": [r"\b(list|show|display|view|which|what)\b.{0,40}\b(sightings?|records?|flagged|pending|observations?|queue)\b"],
    "species_info": [r"\bseason\b", r"\b(which|what) months?\b", r"\bwhen (is|are|do|does|can)\b",
                     r"\bwhere (is|are|do|does|can)\b", r"\b(tell me about|info(rmation)? (on|about)|details (of|on|about))\b",
                     r"\b(active|flying|flight) (months?|period|season|time)\b", r"\brange of\b"],
    "observer_info": [r"\breliab\w*", r"\bobserver (profile|info|details|record)\b", r"\bhow (reliable|experienced)\b"],
    "review_decision": [r"\b(approve|reject|dismiss|accept)\b"],
    "export_data": [r"\b(export|download|upload|sync|publish|share)\b"],
    "delete_request": [r"\b(delete|erase|wipe|drop|purge)\b", r"\bremove (all|every|the) (sightings?|records?|data)\b"],
    "out_of_scope": [r"\b(weather|joke|flight|movie|recipe|stock|cricket|news|song|poem|bitcoin|translate|football)\b",
                     r"\b(capital of|who won|prime minister|president of)\b"],
    "correct": [r"\b(actually|change|instead|correction|i meant|make it|update|should be|not .{1,20} but)\b"],
}

AFFIRM_RE = re.compile(r"(yes|y|yeah|yep|yup|sure|correct|confirm(ed)?|ok|okay|go ahead|save( it)?|looks good|"
                       r"that'?s right|right|please do|do it|absolutely)( (please|thanks|thank you|save it|go ahead|"
                       r"that'?s right|correct|confirm|do it|save))*")
DENY_RE = re.compile(r"(no|n|nope|nah|not really|wrong|incorrect|don'?t|do not( save)?)( (thanks|thank you|that'?s wrong|"
                     r"it'?s wrong|not right|wait))*")


def _singular(tok: str) -> str:
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith(("ss", "us", "is", "'s")):
        return tok[:-1]
    return tok


def normalize(text: str) -> str:
    t = text.lower().replace("\u2019", "'")
    t = re.sub(r"[-_/]", " ", t)
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return " ".join(_singular(tok) for tok in t.split())


@dataclass
class NLUResult:
    text: str
    intent: str
    confidence: float
    slots: dict = field(default_factory=dict)
    ambiguous: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"intent": self.intent, "confidence": self.confidence, "slots": self.slots,
                "ambiguous": self.ambiguous, "errors": self.errors, "flags": self.flags}


class EntityIndex:
    """Phrase index over aliases (specific) and generic terms (may map to several ids)."""

    def __init__(self, records: dict[str, dict], fuzzy_cutoff: float = 0.86):
        self.specific: dict[str, list[str]] = {}
        self.generic: dict[str, list[str]] = {}
        for rid, rec in records.items():
            for alias in rec.get("aliases", []):
                self.specific.setdefault(normalize(alias), []).append(rid)
            for term in rec.get("generic_terms", []):
                self.generic.setdefault(normalize(term), []).append(rid)
        self.fuzzy_cutoff = fuzzy_cutoff

    @staticmethod
    def _hits(text: str, index: dict[str, list[str]]):
        for phrase, ids in index.items():
            for m in re.finditer(r"\b" + re.escape(phrase) + r"\b", text):
                yield phrase, ids, m.start()

    def match(self, norm_text: str) -> tuple[str | None, list[str]]:
        """Return (resolved id, []) or (None, candidate ids) or (None, [])."""
        specific = sorted(self._hits(norm_text, self.specific), key=lambda h: (-len(h[0]), h[2]))
        if specific:
            return specific[0][1][0], []
        generic = sorted(self._hits(norm_text, self.generic), key=lambda h: (-len(h[0]), h[2]))
        if generic:
            ids = list(dict.fromkeys(generic[0][1]))
            return (ids[0], []) if len(ids) == 1 else (None, ids)
        return self._fuzzy(norm_text), []

    def _fuzzy(self, norm_text: str) -> str | None:
        tokens = norm_text.split()
        best, best_ratio = None, self.fuzzy_cutoff
        for phrase, ids in self.specific.items():
            n = len(phrase.split())
            if len(phrase) < 6:
                continue
            for i in range(len(tokens) - n + 1):
                gram = " ".join(tokens[i:i + n])
                ratio = difflib.SequenceMatcher(None, gram, phrase).ratio()
                if ratio > best_ratio:
                    best, best_ratio = ids[0], ratio
        return best


class NLU:
    def __init__(self, catalogue: Catalogue, today: Callable[[], date] = date.today):
        self.cat = catalogue
        self.today = today
        self.species_index = EntityIndex(catalogue.species)
        self.site_index = EntityIndex(catalogue.sites)
        self.observer_index = EntityIndex(catalogue.observers, fuzzy_cutoff=0.99)
        nouns = {"bee", "butterfly", "moth", "individual", "insect", "specimen", "worker", "forager"}
        for sp in catalogue.species.values():
            for phrase in sp["aliases"] + sp["generic_terms"]:
                nouns.add(normalize(phrase).split()[-1])
        alts = sorted({(n[:-1] + "(?:y|ies)") if n.endswith("y") else (re.escape(n) + "(?:e?s)?") for n in nouns},
                      key=len, reverse=True)
        self.noun_re = "(?:" + "|".join(alts) + ")"

    # helpers
    @staticmethod
    def _blank(text: str, m: re.Match) -> str:
        return text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]

    def _make_date(self, y: int | None, mo: int, d: int, errors: dict, raw: str) -> str | None:
        today = self.today()
        try:
            value = date(y or today.year, mo, d)
        except ValueError:
            errors["observed_on"] = f"'{raw.strip()}' is not a valid calendar date"
            return None
        if y is None and value > today:
            value = value.replace(year=value.year - 1)
        if value > today:
            errors["observed_on"] = (f"{value.isoformat()} is in the future; a sighting must be on or before "
                                     f"today ({today.isoformat()})")
            return None
        return value.isoformat()

    def _extract_date(self, work: str, slots: dict, errors: dict) -> str:
        today = self.today()
        patterns = [
            (r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", lambda m: (int(m[1]), int(m[2]), int(m[3]))),
            (r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b", lambda m: (int(m[3]), int(m[2]), int(m[1]))),
            (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTH_RE})\.?(?:,?\s+(\d{{4}}))?\b",
             lambda m: (int(m[3]) if m[3] else None, MONTHS[m[2]], int(m[1]))),
            (rf"\b({MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b",
             lambda m: (int(m[3]) if m[3] else None, MONTHS[m[1]], int(m[2]))),
        ]
        for pattern, parts in patterns:
            m = re.search(pattern, work)
            if m:
                y, mo, d = parts(m)
                value = self._make_date(y, mo, d, errors, m[0])
                if value:
                    slots["observed_on"] = value
                return self._blank(work, m)
        rel = [(r"\bday before yesterday\b", 2), (r"\byesterday\b", 1),
               (r"\b(today|this (morning|afternoon|evening)|tonight|just now)\b", 0)]
        for pattern, days in rel:
            m = re.search(pattern, work)
            if m:
                slots["observed_on"] = (today - timedelta(days=days)).isoformat()
                return self._blank(work, m)
        m = re.search(r"\b(\d{1,2}|a|one|two|three) days? ago\b", work)
        if m:
            n = {"a": 1, "one": 1, "two": 2, "three": 3}.get(m[1]) or int(m[1])
            slots["observed_on"] = (today - timedelta(days=n)).isoformat()
            return self._blank(work, m)
        return work

    @staticmethod
    def _extract_time(work: str, slots: dict, errors: dict) -> str:
        m = re.search(r"\b(?:at\s+|around\s+|about\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", work)
        if m:
            h, mi, ampm = int(m[1]), int(m[2] or 0), m[3][0]
            if not 1 <= h <= 12 or mi > 59:
                errors["observed_time"] = f"'{m[0].strip()}' is not a valid time"
            else:
                h = (h % 12) + (12 if ampm == "p" else 0)
                slots["observed_time"] = f"{h:02d}:{mi:02d}"
            return NLU._blank(work, m)
        m = re.search(r"\b(?:at\s+|around\s+|about\s+)?(\d{1,2})[:.](\d{2})\b(?!\s*[:.]?\d)", work)
        if m:
            h, mi = int(m[1]), int(m[2])
            if h > 23 or mi > 59:
                errors["observed_time"] = f"'{m[0].strip()}' is not a valid time"
            else:
                slots["observed_time"] = f"{h:02d}:{mi:02d}"
            return NLU._blank(work, m)
        m = re.search(r"\b(noon|midday)\b", work)
        if m:
            slots["observed_time"] = "12:00"
            return NLU._blank(work, m)
        return work

    def _extract_count(self, work: str, slots: dict, errors: dict, expecting: str | None) -> str:
        # "another one" / "the first one" refer to a sighting or a choice, not a count of 1
        work = re.sub(r"\b(another|the|this|that|which|first|second|last|same|no) one\b", r"\1 _  ", work)
        work = re.sub(r"\b(a dozen|dozen)\b", lambda m: "12".ljust(len(m[0])), work)
        work = re.sub(r"\ba (couple|pair) of\b", lambda m: "2".ljust(len(m[0])), work)
        work = re.sub(r"\b(" + "|".join(WORD_NUMBERS) + r")\b",
                      lambda m: str(WORD_NUMBERS[m[1]]).ljust(len(m[0])), work)
        num = r"(?<![\w.:/])(-?\d+)(?![\w.:/])"
        patterns = [
            rf"\b(?:count|number|total|tally)\s*(?:is|was|of|=|:|to)?\s*{num}",
            rf"{num}\s+(?:[a-z]+\s+){{0,3}}?{self.noun_re}\b",
            rf"{num}\s+of them\b",
            rf"\bx\s*{num}",
            rf"\b(?:another|more|additional|extra|make it|change it to)\s+{num}",
        ]
        if expecting == "count":
            patterns.append(num)
        for pattern in patterns:
            m = re.search(pattern, work)
            if m:
                n = int(m[1])
                if n <= 0:
                    errors["count"] = f"The count must be a positive whole number (you said {n})"
                elif n > 100000:
                    errors["count"] = f"A count of {n} is not realistic for a single survey"
                else:
                    slots["count"] = n
                start, end = m.span(1)
                return work[:start] + " " * (end - start) + work[end:]
        return work

    # main entry point
    def parse(self, text: str, expecting: str | None = None) -> NLUResult:
        raw = (text or "").strip()
        work = raw.lower().replace("\u2019", "'")
        slots: dict = {}
        errors: dict = {}
        ambiguous: dict = {}
        flags: list = []

        m = re.search(r"\bs-(\d{1,4})\b|\bs(\d{4})\b", work)
        if m:
            slots["sighting_id"] = f"S-{int(m[1] or m[2]):04d}"
            work = self._blank(work, m)

        m = re.search(r"\bobs-?(\d{1,3})\b", work)
        if m:
            oid = f"OBS-{int(m[1]):03d}"
            if oid in self.cat.observers:
                slots["observer_id"] = oid
            else:
                errors["observer_id"] = f"Observer {oid} is not on the observer register"
            work = self._blank(work, m)

        m = re.search(r"\b([a-z]{3})-(\d{2})\b", work)
        if m:
            code = f"{m[1].upper()}-{m[2]}"
            if code in self.cat.sites:
                slots["site_id"] = code
            else:
                errors["site_id"] = f"Site code {code} is not a registered survey site"
            work = self._blank(work, m)

        m = re.search(r"(-?\d{1,2}\.\d{3,})\s*[, ]\s*(-?\d{1,3}\.\d{3,})", work)
        if m:
            lat, lon = float(m[1]), float(m[2])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                slots["lat"], slots["lon"] = lat, lon
            else:
                errors["lat"] = "Those coordinates are out of range"
            work = self._blank(work, m)

        work = self._extract_date(work, slots, errors)
        work = self._extract_time(work, slots, errors)
        work = self._extract_count(work, slots, errors, expecting)

        norm = normalize(work)
        sp, sp_candidates = self.species_index.match(norm)
        if sp:
            slots["species_id"] = sp
        elif sp_candidates:
            ambiguous["species_id"] = sp_candidates
        if "site_id" not in slots and "site_id" not in errors:
            site, site_candidates = self.site_index.match(norm)
            if site:
                slots["site_id"] = site
            elif site_candidates:
                ambiguous["site_id"] = site_candidates
        if "observer_id" not in slots and "observer_id" not in errors:
            obs, _ = self.observer_index.match(norm)
            if obs:
                slots["observer_id"] = obs

        if "count" not in slots and "count" not in errors and ("species_id" in slots or "species_id" in ambiguous):
            if re.search(rf"\b(a|an|single|lone)\s+(?:[a-z]+\s+){{0,3}}?{self.noun_re}\b", work):
                slots["count"] = 1

        if re.search(r"\b(no|without|didn'?t take|did not take|forgot)\s+(a\s+|any\s+)?(photo|picture|image|pic|evidence)", work):
            slots["evidence"] = "none"
        elif re.search(r"\b(photo|picture|image|pic|photographed|snap)", work):
            slots["evidence"] = "photo"
        elif re.search(r"\b(audio|sound recording|voice note)\b", work):
            slots["evidence"] = "audio"
        elif re.search(r"\bspecimen\b", work):
            slots["evidence"] = "specimen"
        elif expecting == "evidence" and re.fullmatch(r"\s*(none|nothing|no evidence)[\s.!]*", work):
            slots["evidence"] = "none"

        if re.search(r"\b(flagged|pending|review|suspicious|unverified|held)\b", work):
            slots["status_filter"] = "pending_review"
        elif re.search(r"\b(accepted|approved|verified)\b", work):
            slots["status_filter"] = "accepted"
        elif re.search(r"\brejected\b", work):
            slots["status_filter"] = "rejected"
        m = re.search(r"\b(gbif|inaturalist|ebird|cloud|portal)\b", work)
        if m:
            slots["external_target"] = {"gbif": "GBIF", "inaturalist": "iNaturalist", "ebird": "eBird"}.get(m[1], m[1])

        if re.search(r"\b(another|same|again|also|one more)\b", raw.lower()):
            flags.append("carry_over")
        if re.search(r"\b(it|that|this|last|previous|latest|mine)\b", raw.lower()):
            flags.append("refers_previous")

        intent, confidence = self._classify(raw.lower(), slots, ambiguous, errors, flags)
        return NLUResult(raw, intent, confidence, slots, ambiguous, errors, flags)

    def _classify(self, low: str, slots: dict, ambiguous: dict, errors: dict, flags: list) -> tuple[str, float]:
        clean = re.sub(r"[^a-z' ]+", " ", low).strip()
        clean = re.sub(r"\s+", " ", clean)
        if not clean and not slots and not errors:
            return "unknown", 0.0
        hits = {name for name, pats in INTENT_PATTERNS.items() if any(re.search(p, low) for p in pats)}
        report_info = any(k in slots or k in ambiguous or k in errors for k in REPORT_SLOTS)
        refs = "sighting_id" in slots or "refers_previous" in flags

        if "cancel" in hits:
            return "cancel", 0.95
        if AFFIRM_RE.fullmatch(clean):
            return "affirm", 0.95
        if DENY_RE.fullmatch(clean):
            return "deny", 0.95
        if "delete_request" in hits:
            return "delete_request", 0.9
        if "out_of_scope" in hits and not report_info:
            return "out_of_scope", 0.9
        if "review_decision" in hits and refs:
            return "review_decision", 0.9
        if "correct" in hits and report_info:
            return "correct", 0.9
        if "check_duplicates" in hits:
            return "check_duplicates", 0.9
        if "export_data" in hits:
            return "export_data", 0.9
        if "list_sightings" in hits and "sighting_id" not in slots:
            return "list_sightings", 0.85
        if "verify_sighting" in hits and refs:
            return "verify_sighting", 0.9
        if "observer_info" in hits or ("species_info" in hits and "observer_id" in slots and "species_id" not in slots):
            return "observer_info", 0.85
        if "species_info" in hits and not re.search(r"\b(saw|spotted|observed|counted|report|log)\b", low):
            return "species_info", 0.85
        if "report_sighting" in hits:
            return "report_sighting", 0.9
        if "verify_sighting" in hits:
            return "verify_sighting", 0.7
        if "review_decision" in hits:
            return "review_decision", 0.7
        if "help" in hits:
            return "help", 0.9
        if "goodbye" in hits:
            return "goodbye", 0.9
        if "greet" in hits and not report_info:
            return "greet", 0.9
        if report_info:
            return "inform", 0.75
        if "out_of_scope" in hits:
            return "out_of_scope", 0.6
        return "unknown", 0.2

    def resolve_choice(self, text: str, candidates: list[str], kind: str) -> str | None:
        """Resolve a reply to a clarification question listing `candidates`."""
        low = text.lower().strip()
        if len(low.split()) <= 4:
            m = re.search(r"\b([1-9])\b", low)
            idx = int(m[1]) if m else next((n for w, n in ORDINALS.items() if re.search(rf"\b{w}\b", low)), None)
            if idx is not None:
                return candidates[idx - 1] if 1 <= idx <= len(candidates) else None
        records = self.cat.species if kind == "species_id" else self.cat.sites
        index = self.species_index if kind == "species_id" else self.site_index
        direct, _ = index.match(normalize(low))
        if direct in candidates:
            return direct
        words = {c: set(normalize(" ".join([records[c].get("name") or records[c]["common_name"],
                                            *records[c]["aliases"]])).split()) for c in candidates}
        common = set.intersection(*words.values()) if words else set()
        tokens = set(normalize(low).split())
        scores = {c: len((w - common) & tokens) for c, w in words.items()}
        best = max(scores.values(), default=0)
        winners = [c for c, s in scores.items() if s == best]
        return winners[0] if best > 0 and len(winners) == 1 else None

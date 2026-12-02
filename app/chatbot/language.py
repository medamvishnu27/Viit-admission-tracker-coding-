"""Telugu / English handling for the chatbot. Plain Python, no AI."""
import re

_TELUGU = re.compile(r"[ఀ-౿]")
_LATIN = re.compile(r"[A-Za-z]")

# Common romanised-Telugu words ("Tenglish") that parents type on phones.
_TENGLISH = {
    "enti", "emiti", "entha", "enta", "ela", "elaa", "ekkada", "eppudu", "evaru", "kavali", "kaavali",
    "cheppandi", "cheppu", "undi", "unda", "unnaya", "ledu", "leda", "meeru", "nenu", "naaku", "maa",
    "abbayi", "ammayi", "chesukovali", "ivvali", "chala", "andi", "kosam", "lo", "ki", "ku",
    "untunda", "untundi", "unnara", "unnayi", "cheyali", "emi", "kada", "kani", "inka", "tho",
    "vasthunda", "vastunda", "ostunda", "rojulu", "dabbulu", "eppati", "nundi", "varaku",
}

HANDOFF_MESSAGE_TE = (
    "ఈ ప్రశ్నకు నేను ఖచ్చితమైన సమాధానం ఇవ్వలేను. మీ ప్రశ్నను మా అడ్మిషన్స్ కౌన్సెలర్‌కు పంపాను. "
    "వారు మిమ్మల్ని సంప్రదిస్తారు. దయచేసి మీ ఫోన్ నంబర్ లేదా ఈమెయిల్ ఇవ్వండి."
)


def detect_language(text: str) -> str:
    """'te' when the message is mostly Telugu script, or clearly romanised Telugu; else 'en'."""
    te = len(_TELUGU.findall(text))
    la = len(_LATIN.findall(text))
    if te and te >= la * 0.5:
        return "te"
    words = re.findall(r"[a-z]+", text.lower())
    if words:
        hits = sum(1 for w in words if w in _TENGLISH)
        if hits >= 2 and hits / len(words) >= 0.25:
            return "te"
    return "en"


def has_telugu_script(text: str) -> bool:
    return bool(_TELUGU.search(text))

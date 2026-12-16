#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
srt_ai_el.py — Μετάφραση αγγλικών υποτίτλων (.srt) σε ελληνικά με AI (LLM),
όχι με Google Translate.

Τρέχει άμεσα: μόνο Python 3.9+, καμία εγκατάσταση πακέτων (μόνο stdlib).

Χρήση:
    python srt_ai_el.py movie.srt
    python srt_ai_el.py movie.srt -o movie.el.srt
    python srt_ai_el.py movie.srt --provider groq
    python srt_ai_el.py            (ανοίγει παράθυρο επιλογής αρχείου)

Providers (AI):
    gemini      Δωρεάν API key από aistudio.google.com/apikey -> GEMINI_API_KEY
                (Gemini AI μοντέλο, όχι Google Translate· προτεινόμενο για ελληνικά)
    groq        Δωρεάν API key από console.groq.com/keys     -> GROQ_API_KEY
    openrouter  Δωρεάν μοντέλα από openrouter.ai             -> OPENROUTER_API_KEY
    openai      Επί πληρωμή                                   -> OPENAI_API_KEY
    ollama      Τοπικά, δωρεάν, χωρίς key (ollama.com, π.χ. `ollama pull qwen2.5:7b`)
    mock        Offline δοκιμή της μορφής SRT χωρίς AI (για έλεγχο)

Το key μπορεί να μπει είτε ως environment variable είτε σε αρχείο `.env`
δίπλα στο πρόγραμμα, π.χ. μία γραμμή:  GEMINI_API_KEY=το_key_σου
Έλεγχος ότι το key δουλεύει:  python srt_ai_el.py --check
Αν δεν βρεθεί key, το πρόγραμμα σε καθοδηγεί να το βάλεις επί τόπου.

Χαρακτηριστικά:
  - Κρατάει ακριβώς χρόνους και αρίθμηση
  - Μεταφράζει σε παρτίδες με συμφραζόμενα (ιδιωματισμοί, αστεία, φύλο ομιλητή)
  - Φυσικά προφορικά ελληνικά, κοντές γραμμές υποτίτλων (έως 42 χαρακτήρες, έως 2 γραμμές)
  - Κρατάει <i>...</i> tags και παύλες διαλόγου
  - Resume: αν διακοπεί, συνεχίζει από εκεί που έμεινε
  - Glossary προαιρετικά: αρχείο με γραμμές  English=Ελληνικά  για ονόματα/όρους
"""

import argparse
import json
import os
import re
import sys
import textwrap
import time
import urllib.error
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------- SRT parsing

TIME_RE = re.compile(
    r"(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})"
)


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "iso-8859-1", "cp1253"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_srt(text: str):
    """Επιστρέφει λίστα cues: dict(index, start, end, text)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = re.split(r"\n\s*\n", text.strip())
    cues = []
    for block in blocks:
        lines = [ln.rstrip() for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        time_idx = None
        for i, ln in enumerate(lines):
            if TIME_RE.search(ln):
                time_idx = i
                break
        if time_idx is None:
            continue
        m = TIME_RE.search(lines[time_idx])
        start, end = m.group(1), m.group(2)
        body = " ".join(lines[time_idx + 1:]).strip()
        body = re.sub(r"\s+", " ", body)
        if not body:
            continue
        cues.append({"index": len(cues) + 1, "start": start, "end": end, "text": body})
    return cues


def wrap_subtitle(text: str, width: int = 42) -> str:
    """Σπάει σε έως 2 γραμμές, ισορροπημένες, χωρίς να χαλάει απλά tags."""
    text = text.strip()
    if len(text) <= width:
        return text
    # Προσπάθεια ισορροπημένου σπασίματος σε 2 γραμμές
    plain = re.sub(r"</?[a-zA-Z]+>", "", text)
    if len(plain) <= width * 2:
        words = text.split()
        best, best_diff = None, 10 ** 9
        for i in range(1, len(words)):
            l1 = " ".join(words[:i])
            l2 = " ".join(words[i:])
            p1 = re.sub(r"</?[a-zA-Z]+>", "", l1)
            p2 = re.sub(r"</?[a-zA-Z]+>", "", l2)
            if len(p1) > width or len(p2) > width:
                continue
            diff = abs(len(p1) - len(p2))
            if diff < best_diff:
                best, best_diff = (l1, l2), diff
        if best:
            return best[0] + "\n" + best[1]
    lines = textwrap.wrap(text, width=width, break_long_words=False, break_on_hyphens=False)
    if len(lines) <= 3:
        return "\n".join(lines)
    # Πολύ μακρύ: έως 3 γραμμές των 42, αντί για μία γραμμή που ξεχειλίζει στην οθόνη
    return lines[0] + "\n" + lines[1] + "\n" + " ".join(lines[2:])


def write_srt(cues, translations, out_path: Path):
    parts = []
    for cue in cues:
        tr = translations.get(str(cue["index"]), cue["text"])
        parts.append(f"{cue['index']}\n{cue['start']} --> {cue['end']}\n{wrap_subtitle(tr)}\n")
    # utf-8-sig: το BOM βοηθάει Windows players να αναγνωρίσουν τα ελληνικά αμέσως.
    out_path.write_text("\n".join(parts), encoding="utf-8-sig")


# ---------------------------------------------------------------- AI providers

SYSTEM_PROMPT = (
    "You are a professional subtitle translator from English to Greek. "
    "Translate meaning, not word-by-word. Use natural spoken Greek as in good film subtitles. "
    "Render idioms, slang and jokes with the closest natural Greek equivalent. "
    "Keep character names unchanged unless a glossary says otherwise. "
    "Use context to choose correct gender and formal/informal address consistently. "
    "Keep each subtitle SHORT: ideally under 80 characters total, so it fits two lines of 42 characters. "
    "Preserve simple formatting tags like <i>...</i> and leading dialogue dashes '- '. "
    "Translate bracketed sounds like [door slams] into Greek inside brackets. "
    "Do not add explanations. Output ONLY the translated lines, each preceded by its marker."
)


def build_prompt(batch, context_texts, glossary, tone):
    lines = []
    if tone == "formal":
        lines.append("Tone: polite/formal Greek where the English is polite.")
    else:
        lines.append("Tone: natural everyday spoken Greek.")
    if glossary:
        lines.append("Glossary (always use these):")
        for k, v in glossary.items():
            lines.append(f"  {k} = {v}")
    if context_texts:
        lines.append("\nContext (previous subtitles, do NOT translate these):")
        for c in context_texts:
            lines.append(f"  {c}")
    lines.append("\nTranslate each numbered subtitle. Keep the exact marker before each translation:")
    for cue in batch:
        lines.append(f"@@@{cue['index']}@@@ {cue['text']}")
    return "\n".join(lines)


def parse_ai_response(resp: str, batch):
    """Παίρνει dict index->translation από απάντηση με markers @@@n@@@."""
    found = {}
    parts = re.split(r"@@@(\d+)@@@", resp)
    # parts: [prefix, idx, text, idx, text, ...]
    for i in range(1, len(parts) - 1, 2):
        idx = parts[i]
        txt = parts[i + 1].strip()
        txt = re.sub(r"\s*\n\s*", " ", txt).strip()
        txt = txt.strip('"').strip()
        if txt:
            found[idx] = txt
    expected = {str(c["index"]) for c in batch}
    if set(found.keys()) >= expected:
        return {k: found[k] for k in expected}
    return None


_LOG_HOOK = None


def emit(msg):
    """Μήνυμα προόδου: στην κονσόλα ή στο GUI αν έχει οριστεί hook."""
    if _LOG_HOOK is not None:
        _LOG_HOOK(str(msg))
    else:
        print(msg)


def http_post_json(url, payload, headers=None, timeout=120):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def call_openai_style(base_url, api_key, model, system, user, extra_headers=None):
    headers = {"Authorization": f"Bearer {api_key}"}
    if extra_headers:
        headers.update(extra_headers)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.3,
    }
    out = http_post_json(base_url, payload, headers)
    return out["choices"][0]["message"]["content"]


GEMINI_CANDIDATES = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
    "gemini-flash-latest",
]
_chosen_gemini_model = None


def save_env_value(name, value):
    env_path = Path(__file__).resolve().parent / ".env"
    try:
        existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
        lines = [ln for ln in existing.splitlines() if not ln.strip().startswith(name + "=")]
        lines.append(f"{name}={value}")
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass
    os.environ[name] = value


def call_gemini(api_key, model, system, user):
    """Καλεί Gemini με αυτόματη αλλαγή μοντέλου αν το πρώτο δώσει 404 (νέα keys)."""
    global _chosen_gemini_model
    if _chosen_gemini_model:
        candidates = [_chosen_gemini_model]
    elif model:
        candidates = [model] + [c for c in GEMINI_CANDIDATES if c != model]
    else:
        candidates = list(GEMINI_CANDIDATES)
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0.3},
    }
    last_err = None
    for cand in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand}:generateContent?key={api_key}"
        try:
            out = http_post_json(url, payload)
            text = out["candidates"][0]["content"]["parts"][0]["text"]
            if _chosen_gemini_model != cand:
                _chosen_gemini_model = cand
                if cand != model:
                    emit(f"  Το μοντέλο {model} δεν είναι διαθέσιμο για το key σου. Χρησιμοποιώ {cand}.")
                save_env_value("GEMINI_MODEL", cand)
            return text
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 404 and cand != candidates[-1]:
                emit(f"  Μοντέλο {cand}: 404, δοκιμάζω επόμενο...")
                continue
            raise
    raise last_err


def call_ollama(model, system, user):
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "options": {"temperature": 0.3},
    }
    out = http_post_json("http://localhost:11434/api/chat", payload, timeout=300)
    return out["message"]["content"]


MOCK_DICT = {
    "hello": "Γεια σου", "thank you": "Ευχαριστώ", "yes": "Ναι", "no": "Όχι",
}


def call_mock(system, user):
    # Μόνο για offline έλεγχο μορφής: επιστρέφει markers με «μετάφραση»-placeholder.
    out = []
    for m in re.finditer(r"@@@(\d+)@@@\s*(.+)", user):
        idx, txt = m.group(1), m.group(2).strip()
        low = txt.lower().strip(" .!?")
        out.append(f"@@@{idx}@@@ {MOCK_DICT.get(low, '[EL] ' + txt)}")
    return "\n".join(out)


PROVIDERS = {
    "groq": {
        "env": "GROQ_API_KEY",
        # Το llama-3.3-70b-versatile αποσύρθηκε από το free tier τον Αύγ 2026.
        "default_model": "openai/gpt-oss-120b",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "kind": "openai",
        "default_delay": 10,
    },
    "openai": {
        "env": "OPENAI_API_KEY",
        "default_model": "gpt-4o-mini",
        "url": "https://api.openai.com/v1/chat/completions",
        "kind": "openai",
    },
    "openrouter": {
        "env": "OPENROUTER_API_KEY",
        "default_model": "meta-llama/llama-3.3-70b-instruct:free",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "kind": "openai",
    },
    "gemini": {
        "env": "GEMINI_API_KEY",
        # Το gemini-2.5-flash δεν είναι πλέον διαθέσιμο σε νέα keys (404).
        "default_model": "gemini-3.5-flash-lite",
        "kind": "gemini",
        # Δωρεάν όριο ~15 αιτήματα/λεπτό: 4s ανάμεσα σε παρτίδες κρατάει ρυθμό με περιθώριο.
        "default_delay": 4,
    },
    "ollama": {"env": None, "default_model": "qwen2.5:7b", "kind": "ollama"},
    "pollinations": {
        "env": None,
        "default_model": "openai",
        "url": "https://text.pollinations.ai/openai",
        "kind": "openai",
        "no_key": True,
    },
    "mock": {"env": None, "default_model": "mock", "kind": "mock"},
}


def _parse_env_file(p):
    vals = {}
    try:
        for ln in Path(p).read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            k, v = ln.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and v:
                vals[k] = v
    except OSError:
        pass
    return vals


def import_existing_keys(search_roots=None):
    """Βρίσκει key από παλιότερους φακέλους srt-ai-translator (π.χ. v2) και το εισάγει.

    Έτσι ο χρήστης δεν χρειάζεται να ξανακάνει επικόλληση key σε κάθε νέα έκδοση.
    Επιστρέφει το όνομα φακέλου από όπου βρέθηκε key, ή None.
    """
    keys = ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "GEMINI_MODEL")
    if any(os.environ.get(k) for k in keys[:4]):
        return None
    script_dir = Path(__file__).resolve().parent
    roots = search_roots or [script_dir.parent, script_dir.parent.parent, Path.cwd().parent,
                             Path.home() / "Desktop", Path.home()]
    seen = set()
    for root in roots:
        try:
            root = Path(root)
            if str(root) in seen or not root.exists():
                continue
            seen.add(str(root))
            for folder in sorted(root.glob("srt-ai-translator*")):
                if folder.resolve() == script_dir:
                    continue
                env_file = folder / ".env"
                if not env_file.exists():
                    continue
                vals = _parse_env_file(env_file)
                found = {k: vals[k] for k in keys if vals.get(k)}
                if any(found.get(k) for k in keys[:4]):
                    for k, v in found.items():
                        os.environ.setdefault(k, v)
                        save_env_value(k, v)
                    return folder.name
        except OSError:
            continue
    return None


def load_dotenv():
    """Διαβάζει .env δίπλα στο πρόγραμμα ή στον τρέχοντα φάκελο (χωρίς πακέτα)."""
    candidates = [Path(__file__).resolve().parent / ".env", Path.cwd() / ".env"]
    seen = set()
    for p in candidates:
        if str(p) in seen or not p.exists():
            continue
        seen.add(str(p))
        for k, v in _parse_env_file(p).items():
            if k not in os.environ:
                os.environ[k] = v
    # Το Gemini δέχεται και GOOGLE_API_KEY
    if not os.environ.get("GEMINI_API_KEY") and os.environ.get("GOOGLE_API_KEY"):
        os.environ["GEMINI_API_KEY"] = os.environ["GOOGLE_API_KEY"]
    # Αν δεν υπάρχει key, ψάξε παλιότερους φακέλους του προγράμματος
    import_existing_keys()


def read_clipboard_text():
    """Διαβάζει κείμενο από το πρόχειρο χωρίς εξωτερικά πακέτα (Windows/macOS/Linux)."""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            CF_UNICODETEXT = 13
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            if not user32.OpenClipboard(None):
                return None
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return None
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return None
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        elif sys.platform == "darwin":
            import subprocess
            return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5).stdout
        else:
            import subprocess
            for cmd in (["xclip", "-o", "-selection", "clipboard"], ["xsel", "-b"]):
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                    if r.returncode == 0:
                        return r.stdout
                except Exception:
                    continue
    except Exception:
        return None
    return None


def detect_key_in_text(text):
    """Αναγνωρίζει Gemini/Groq key μέσα σε κείμενο προχείρου. Επιστρέφει (provider, key)."""
    if not text:
        return None, None
    t = text.strip()
    m = re.search(r"(gsk_[A-Za-z0-9_\-]{20,})", t)
    if m:
        return "groq", m.group(1)
    m = re.search(r"(AIza[A-Za-z0-9_\-]{20,})", t)
    if m:
        return "gemini", m.group(1)
    # Νέα Gemini authorization keys μπορεί να μην ξεκινούν με AIza· δεχόμαστε μακρύ token χωρίς κενά
    if re.fullmatch(r"[A-Za-z0-9_\.\-]{30,}", t):
        return "gemini", t
    return None, None


def describe_error(e):
    """Φιλική εξήγηση σφάλματος + δευτερόλεπτα αναμονής (None αν δεν είναι rate limit)."""
    if isinstance(e, urllib.error.HTTPError):
        retry_after = None
        try:
            ra = e.headers.get("Retry-After") if e.headers else None
            if ra and str(ra).isdigit():
                retry_after = int(ra)
        except Exception:
            pass
        if e.code == 401:
            return "Λάθος ή άκυρο API key (401). Έλεγξε το key στο .env.", None
        if e.code == 403:
            return "Απαγορεύτηκε η πρόσβαση (403). Ίσως το key δεν έχει δικαίωμα ή η περιοχή/μοντέλο δεν επιτρέπεται.", None
        if e.code == 404:
            return "Δεν βρέθηκε το μοντέλο (404). Δοκίμασε άλλο --model.", None
        if e.code == 429:
            return "Όριο δωρεάν χρήσης (429). Περιμένω και συνεχίζω μόνος μου.", retry_after or 30
        return f"Σφάλμα API {e.code}: {e.reason}", None
    if isinstance(e, urllib.error.URLError):
        return f"Πρόβλημα σύνδεσης: {e.reason}", None
    return str(e), None


def ollama_available():
    try:
        req = urllib.request.Request("http://localhost:11434/api/tags")
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def pick_provider(requested):
    if requested and requested != "auto":
        return requested
    for name in ("gemini", "groq", "openrouter", "openai"):
        if os.environ.get(PROVIDERS[name]["env"]):
            return name
    if ollama_available():
        return "ollama"
    return "gemini"  # χωρίς key: ο οδηγός εγκατάστασης θα ζητήσει Gemini ή Groq key


class FatalTranslateError(RuntimeError):
    """Σφάλμα που δεν λύνεται με retry (key, μοντέλο, εξαντλημένο όριο).

    Όταν συμβεί, η μετάφραση σταματάει καθαρά με την πρόοδο σωσμένη,
    αντί να γραφτούν αγγλικοί υπότιτλοι σαν να μεταφράστηκαν.
    """


def translate_batch(provider, model, api_key, batch, context_texts, glossary, tone,
                    retries=5, failed_out=None):
    user = build_prompt(batch, context_texts, glossary, tone)
    kind = PROVIDERS[provider]["kind"]
    last_err = None
    last_was_api_error = False
    for attempt in range(retries):
        wait = 3 * (attempt + 1)
        try:
            if kind == "mock":
                resp = call_mock(SYSTEM_PROMPT, user)
            elif kind == "gemini":
                resp = call_gemini(api_key, model, SYSTEM_PROMPT, user)
            elif kind == "ollama":
                resp = call_ollama(model, SYSTEM_PROMPT, user)
            else:
                key = api_key or ("pollinations" if provider == "pollinations" else "")
                models = [model]
                if provider == "groq" and model == "openai/gpt-oss-120b":
                    models.append("openai/gpt-oss-20b")
                resp = None
                for mi, mname in enumerate(models):
                    try:
                        resp = call_openai_style(PROVIDERS[provider]["url"], key, mname, SYSTEM_PROMPT, user)
                        break
                    except urllib.error.HTTPError as he:
                        if he.code == 404 and mi < len(models) - 1:
                            emit(f"  Μοντέλο {mname}: 404, δοκιμάζω {models[mi + 1]}...")
                            continue
                        raise
            parsed = parse_ai_response(resp, batch)
            if parsed:
                return parsed
            last_err = RuntimeError("Η απάντηση του AI δεν είχε όλα τα markers")
            last_was_api_error = False
        except FatalTranslateError:
            raise
        except Exception as e:  # noqa: BLE001 - θέλουμε retry σε κάθε σφάλμα δικτύου/API
            msg, rate_wait = describe_error(e)
            last_err = RuntimeError(msg)
            last_was_api_error = True
            if rate_wait:
                wait = rate_wait
            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404):
                emit(f"  !! {msg}")
                # Σφάλμα key/μοντέλου: σταμάτα καθαρά. Ποτέ μην γράφεις αγγλικά ως «μεταφρασμένα».
                raise FatalTranslateError(msg)
        if attempt < retries - 1:
            emit(f"  ...προσπάθεια {attempt + 2} σε {wait}s ({last_err})")
            time.sleep(wait)
    if last_was_api_error:
        # Εξαντλήθηκαν οι προσπάθειες σε σφάλμα API/δικτύου (π.χ. ημερήσιο όριο 429).
        # Σταμάτα με την πρόοδο σωσμένη· το χώρισμα παρτίδας θα έκαιγε κι άλλα αιτήματα.
        raise FatalTranslateError(str(last_err))
    # Μόνο η μορφή της απάντησης φταίει: χώρισε την παρτίδα στη μέση και ξαναδοκίμασε.
    if len(batch) > 1:
        mid = len(batch) // 2
        emit(f"  ...χωρίζω την παρτίδα ({len(batch)} -> {mid}+{len(batch)-mid})")
        a = translate_batch(provider, model, api_key, batch[:mid], context_texts, glossary, tone,
                            retries=2, failed_out=failed_out)
        ctx2 = context_texts + [c["text"] for c in batch[:mid]]
        b = translate_batch(provider, model, api_key, batch[mid:], ctx2[-2:], glossary, tone,
                            retries=2, failed_out=failed_out)
        merged = {}
        merged.update(a or {})
        merged.update(b or {})
        return merged
    emit(f"  !! Απέτυχε ο υπότιτλος #{batch[0]['index']}: {last_err} — κρατάω το αγγλικό κείμενο.")
    if failed_out is not None:
        failed_out.append(batch[0]["index"])
    return {str(batch[0]["index"]): batch[0]["text"]}


# ---------------------------------------------------------------- main

def load_glossary(path):
    g = {}
    if not path:
        return g
    for ln in read_text(Path(path)).splitlines():
        if "=" in ln and not ln.strip().startswith("#"):
            k, v = ln.split("=", 1)
            g[k.strip()] = v.strip()
    return g


def choose_file_gui():
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        f = filedialog.askopenfilename(
            title="Διάλεξε αγγλικό .srt",
            filetypes=[("Subtitles", "*.srt"), ("All files", "*.*")],
        )
        root.destroy()
        return f or None
    except Exception:
        return None


def setup_wizard():
    """Καθοδηγεί τον χρήστη να βάλει δωρεάν key και το σώζει σε .env δίπλα στο πρόγραμμα."""
    print("Δεν βρήκα API key. Πάμε να βάλουμε ένα δωρεάν (2 λεπτά, χωρίς κάρτα):")
    print("  1) Gemini AI (προτεινόμενο για ελληνικά): https://aistudio.google.com/apikey")
    print("     Μπες με Google λογαριασμό, πάτα Create API key και αντέγραψέ το.")
    print("  2) Groq: https://console.groq.com/keys")
    print("     Κάνε εγγραφή, πάτα Create API Key και αντέγραψέ το (ξεκινά με gsk_).")
    clip_provider, clip_key = detect_key_in_text(read_clipboard_text())
    if clip_key:
        ans = input(f"Βρήκα {clip_provider} key στο πρόχειρό σου. Πάτα Enter για να το χρησιμοποιήσω, ή γράψε n για άλλο: ").strip().lower()
        if ans != "n":
            env_name = PROVIDERS[clip_provider]["env"]
            save_env_value(env_name, clip_key)
            print("Το key από το πρόχειρο σώθηκε στο .env (μην το μοιραστείς με κανέναν).")
            return clip_provider, clip_key
    choice = input("Διάλεξε 1 για Gemini ή 2 για Groq [1]: ").strip() or "1"
    provider = "groq" if choice == "2" else "gemini"
    env_name = PROVIDERS[provider]["env"]
    print("Συμβουλή επικόλλησης σε cmd: κάνε δεξί κλικ μέσα στο παράθυρο ή πάτα Ctrl+V.")
    print("Αλλιώς, αντίγραψε πρώτα το key από τον browser και ξανατρέξε το πρόγραμμα· θα το βρει μόνο του.")
    key = input(f"Επικόλλησε εδώ το {env_name} σου (δεν φεύγει από τον υπολογιστή σου): ").strip()
    if not key:
        print("Δεν έβαλες key. Τρέξε ξανά το πρόγραμμα όταν το έχεις.")
        return None, None
    env_path = Path(__file__).resolve().parent / ".env"
    try:
        existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
        lines = [ln for ln in existing.splitlines() if not ln.strip().startswith(env_name + "=")]
        lines.append(f"{env_name}={key}")
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Το key σώθηκε στο {env_path} (μην το μοιραστείς με κανέναν).")
    except OSError as e:
        print(f"Δεν μπόρεσα να σώσω το .env ({e}). Το key θα ισχύει μόνο για αυτή την εκτέλεση.")
    os.environ[env_name] = key
    return provider, key


def resolve_settings(provider_req="auto", model_req=None, api_key_req=None):
    """Επιστρέφει (provider, model, api_key) από .env/environment, για CLI και GUI."""
    load_dotenv()
    provider = pick_provider(provider_req)
    cfg = PROVIDERS[provider]
    model = model_req or cfg["default_model"]
    if provider == "gemini" and not model_req and os.environ.get("GEMINI_MODEL"):
        model = os.environ["GEMINI_MODEL"]
    api_key = api_key_req or (os.environ.get(cfg["env"]) if cfg.get("env") else None)
    return provider, model, api_key


def check_key(provider, model, api_key):
    """Μικρή δοκιμή key+μοντέλου. Επιστρέφει (ok, μήνυμα, μοντέλο_που_δουλεύει)."""
    batch = [
        {"index": 1, "start": "00:00:01,000", "end": "00:00:03,000", "text": "Break a leg tonight, Sarah."},
        {"index": 2, "start": "00:00:03,000", "end": "00:00:05,000", "text": "It's raining cats and dogs out there."},
    ]
    try:
        result = translate_batch(provider, model, api_key, batch, [], {}, "natural", retries=2)
    except FatalTranslateError as e:
        return False, f"Σφάλμα: {e}", model
    if provider == "mock":
        ok = bool(result) and len(result) == 2
    else:
        ok = bool(result) and all("Break a leg" not in v and "raining cats" not in v for v in result.values())
    chosen = _chosen_gemini_model if provider == "gemini" and _chosen_gemini_model else model
    lines = []
    for cue in batch:
        lines.append(f"EN: {cue['text']}")
        lines.append(f"EL: {result.get(str(cue['index']), '(καμία απάντηση)')}")
    return ok, "\n".join(lines), chosen


def run_check(provider, model, api_key):
    """CLI εκδοχή του check_key."""
    print(f"Έλεγχος {provider}/{model} ...")
    ok, msg, chosen = check_key(provider, model, api_key)
    for ln in msg.splitlines():
        print(f"  {ln}")
    if ok:
        if provider == "gemini":
            print(f"Μοντέλο που δουλεύει με το key σου: {chosen} (σώθηκε στο .env)")
        print("Το key δουλεύει. Μπορείς να μεταφράσεις ολόκληρο αρχείο.")
        return 0
    print("Ο έλεγχος δεν πέρασε. Δες το μήνυμα σφάλματος παραπάνω (key, μοντέλο ή όριο).")
    return 2


def translate_file(in_path, out_path, provider, model, api_key, batch_size=20,
                   tone="natural", glossary=None, delay=None, resume=True,
                   progress_cb=None, cancel_event=None):
    """Μεταφράζει ολόκληρο .srt. Χρησιμοποιείται από CLI και GUI.

    progress_cb(done, total) καλείται μετά από κάθε παρτίδα.
    cancel_event: threading.Event· αν τεθεί, σταματάει καθαρά με την πρόοδο σωσμένη.
    Επιστρέφει dict: total, done, out_path, cancelled.
    """
    in_path, out_path = Path(in_path), Path(out_path)
    cues = parse_srt(read_text(in_path))
    if not cues:
        raise ValueError("Δεν βρέθηκαν υπότιτλοι στο αρχείο. Είναι σωστό .srt;")
    glossary = glossary or {}
    progress_path = out_path.with_suffix(out_path.suffix + ".progress.json")
    # Αποτύπωμα του αρχείου πηγής: η πρόοδος ισχύει μόνο για το ίδιο ακριβώς αρχείο,
    # ώστε ένα διορθωμένο .srt με ίδιο όνομα να μην κληρονομεί παλιές μεταφράσεις.
    import hashlib

    fingerprint = hashlib.sha256(in_path.read_bytes()).hexdigest()
    translations = {}
    if progress_path.exists() and resume:
        try:
            saved = json.loads(progress_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict) and "translations" in saved:
                if saved.get("fingerprint") == fingerprint:
                    translations = saved["translations"]
                else:
                    emit("Το αρχείο άλλαξε από την προηγούμενη προσπάθεια· ξεκινάω από την αρχή.")
            elif isinstance(saved, dict):
                translations = saved  # παλιά μορφή προόδου, χωρίς αποτύπωμα
            if translations:
                emit(f"Συνέχιση: βρέθηκαν {len(translations)} έτοιμες μεταφράσεις.")
        except Exception:
            translations = {}

    def save_progress():
        progress_path.write_text(
            json.dumps({"fingerprint": fingerprint, "translations": translations},
                       ensure_ascii=False, indent=1),
            encoding="utf-8")

    if delay is None:
        delay = PROVIDERS[provider].get("default_delay", 2)
    pending = [c for c in cues if str(c["index"]) not in translations]
    total = len(cues)
    done = total - len(pending)
    if progress_cb:
        progress_cb(done, total)
    cancelled = False
    error = None
    failed_cues = []
    i = 0
    while i < len(pending):
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            emit("Η μετάφραση σταμάτησε. Η πρόοδος σώθηκε· μπορείς να συνεχίσεις μετά.")
            break
        batch = pending[i:i + batch_size]
        first_idx = batch[0]["index"]
        context = [c["text"] for c in cues if c["index"] < first_idx][-2:]
        try:
            result = translate_batch(provider, model, api_key, batch, context, glossary, tone,
                                     failed_out=failed_cues)
        except FatalTranslateError as e:
            cancelled = True
            error = str(e)
            save_progress()
            emit(f"Η μετάφραση σταμάτησε στο {done}/{total}: {error}")
            emit("Η πρόοδος σώθηκε. Πάτα ξανά «Μετάφραση» αργότερα για συνέχεια από εκεί.")
            break
        translations.update(result)
        save_progress()
        done += len(batch)
        emit(f"[{done}/{total}] {done * 100 // total}%")
        if progress_cb:
            progress_cb(done, total)
        i += batch_size
        if i < len(pending) and delay > 0:
            waited = 0.0
            while waited < delay:
                if cancel_event is not None and cancel_event.is_set():
                    break
                time.sleep(min(0.2, delay - waited))
                waited += 0.2
    if not cancelled:
        write_srt(cues, translations, out_path)
        try:
            progress_path.unlink()
        except OSError:
            pass
        emit(f"Έτοιμο: {out_path}")
        if failed_cues:
            emit(f"Προσοχή: {len(failed_cues)} υπότιτλοι έμειναν στα αγγλικά "
                 f"(#{', #'.join(str(n) for n in failed_cues[:10])}).")
    return {"total": total, "done": done, "out_path": str(out_path),
            "cancelled": cancelled, "error": error, "untranslated": len(failed_cues)}


def main(argv=None):
    load_dotenv()
    ap = argparse.ArgumentParser(description="Μετάφραση SRT αγγλικά -> ελληνικά με AI")
    ap.add_argument("input", nargs="?", help="Αγγλικό αρχείο .srt")
    ap.add_argument("-o", "--output", help="Έξοδος (προεπιλογή: <όνομα>.el.srt)")
    ap.add_argument("--provider", default="auto",
                    choices=["auto", "groq", "gemini", "openrouter", "openai", "ollama", "pollinations", "mock"])
    ap.add_argument("--model", help="Μοντέλο AI (προεπιλογή ανά provider)")
    ap.add_argument("--api-key", help="API key (αλλιώς από .env ή environment variable)")
    ap.add_argument("--batch", type=int, default=20, help="Υπότιτλοι ανά παρτίδα (προεπιλογή 20)")
    ap.add_argument("--delay", type=float, default=None,
                    help="Δευτερόλεπτα αναμονής ανάμεσα σε παρτίδες (προεπιλογή ανά provider)")
    ap.add_argument("--tone", default="natural", choices=["natural", "formal"])
    ap.add_argument("--glossary", help="Αρχείο όρων: γραμμές English=Ελληνικά")
    ap.add_argument("--no-resume", action="store_true", help="Ξεκίνα από την αρχή, αγνόησε πρόοδο")
    ap.add_argument("--check", action="store_true", help="Έλεγξε μόνο ότι το key/μοντέλο δουλεύει")
    args = ap.parse_args(argv)

    provider = pick_provider(args.provider)
    cfg = PROVIDERS[provider]
    model = args.model or cfg["default_model"]
    if provider == "gemini" and not args.model and os.environ.get("GEMINI_MODEL"):
        model = os.environ["GEMINI_MODEL"]
    api_key = args.api_key or (os.environ.get(cfg["env"]) if cfg.get("env") else None)

    if cfg.get("env") and not api_key and provider not in ("pollinations", "mock", "ollama"):
        if sys.stdin.isatty():
            provider, api_key = setup_wizard()
            if not provider:
                return 2
            cfg = PROVIDERS[provider]
            model = args.model or cfg["default_model"]
        else:
            print(f"Λείπει API key για {provider}. Βάλε το σε αρχείο .env δίπλα στο πρόγραμμα:")
            print(f"  {cfg['env']}=το_key_σου")
            print("Δωρεάν: Gemini https://aistudio.google.com/apikey | Groq https://console.groq.com/keys")
            return 2

    if args.check:
        return run_check(provider, model, api_key)

    in_path_str = args.input
    if not in_path_str:
        in_path_str = choose_file_gui()
        if not in_path_str:
            in_path_str = input("Δώσε το αγγλικό .srt αρχείο: ").strip().strip('"')
    in_path = Path(in_path_str)
    if not in_path.exists():
        print(f"Δεν βρέθηκε το αρχείο: {in_path}")
        return 1

    out_path = Path(args.output) if args.output else in_path.with_suffix("").with_suffix(".el.srt")
    if out_path == in_path:
        out_path = in_path.with_name(in_path.stem + ".el.srt")

    cues = parse_srt(read_text(in_path))
    if not cues:
        print("Δεν βρέθηκαν υπότιτλοι στο αρχείο. Είναι σωστό .srt;")
        return 1

    glossary = load_glossary(args.glossary)
    print(f"Αρχείο: {in_path.name} | Υπότιτλοι: {len(cues)} | AI: {provider}/{model}")
    print(f"Έξοδος: {out_path}")
    result = translate_file(in_path, out_path, provider, model, api_key,
                            batch_size=args.batch, tone=args.tone, glossary=glossary,
                            delay=args.delay, resume=not args.no_resume)
    if result.get("error"):
        print(f"Σταμάτησε στο {result['done']}/{result['total']}: {result['error']}")
        print("Η πρόοδος σώθηκε· τρέξε ξανά την ίδια εντολή αργότερα για συνέχεια.")
        return 2
    if result.get("untranslated"):
        print(f"Προσοχή: {result['untranslated']} υπότιτλοι έμειναν στα αγγλικά.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

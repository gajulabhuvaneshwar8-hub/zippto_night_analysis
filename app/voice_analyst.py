"""
app/voice_analyst.py
Voice-Based AI Analyst (Feature B).
Routes EVERY voice question strictly through app/ai_analyst.answer_question(...)
so zero separate/unverified math paths exist.
Uses browser-native Web Speech API (STT & TTS) + optional Gemini WAV transcription
via Python stdlib urllib.request (zero pyaudio/whisper/ffmpeg/gTTS dependencies).
"""

from __future__ import annotations
import base64
import json
import os
import re
import urllib.request
import duckdb

import ai_analyst as analyst
import analyst_context as actx


def format_for_speech(answer_md: str, caveats: list[str] | None = None, max_chars: int = 480) -> str:
    """Convert markdown/numeric answer into crisp, natural spoken executive prose."""
    txt = str(answer_md or "")
    # Remove fenced code/SQL blocks & inline HTML tags
    txt = re.sub(r"```.*?```", " ", txt, flags=re.DOTALL)
    txt = re.sub(r"<[^>]+>", " ", txt)
    # Remove markdown links -> keep link label
    txt = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", txt)
    # Strip markdown decoration
    txt = re.sub(r"[*_`#>]+", "", txt)
    txt = re.sub(r"^\s*[-•]\s*", "", txt, flags=re.MULTILINE)
    # Natural spoken replacements for finance/analytics symbols
    txt = re.sub(r"₹\s*[−-]\s*([0-9][0-9,]*(?:\.[0-9]+)?[kKmM]?)", r"minus \1 rupees", txt)
    txt = re.sub(r"[−-]\s*₹\s*([0-9][0-9,]*(?:\.[0-9]+)?[kKmM]?)", r"minus \1 rupees", txt)
    txt = re.sub(r"₹\s*\+\s*([0-9][0-9,]*(?:\.[0-9]+)?[kKmM]?)", r"plus \1 rupees", txt)
    txt = re.sub(r"\+\s*₹\s*([0-9][0-9,]*(?:\.[0-9]+)?[kKmM]?)", r"plus \1 rupees", txt)
    txt = re.sub(r"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?[kKmM]?)", r"\1 rupees", txt)
    txt = txt.replace("−", "minus ")
    txt = txt.replace("4 → 2", "4 to 2").replace("8 → 4", "8 to 4")
    txt = txt.replace("→", " to ").replace("–", " to ").replace("—", ", ")
    txt = txt.replace("55+ ord/sn", "55 plus orders per store night")
    txt = txt.replace("ord/sn", "orders per store night")
    txt = txt.replace("Wks", "weeks").replace("Wk", "week")
    txt = txt.replace("%", " percent")
    txt = re.sub(r"\bCI\b", "confidence interval", txt)
    txt = txt.replace("<=", "at most ").replace(">=", "at least ").replace("≤", "at most ").replace("≥", "at least ")
    txt = re.sub(r"\s+", " ", txt).strip()

    # Keep first 2-3 sentences within budget
    sentences = re.split(r"(?<=[.!?])\s+", txt)
    spoken = ""
    for s in sentences:
        if not s:
            continue
        if len(spoken) + len(s) + 1 <= max_chars:
            spoken = f"{spoken} {s}".strip()
        else:
            break
    if not spoken:
        spoken = txt[:max_chars].rsplit(" ", 1)[0] + "."

    # Append concise spoken caveat when short enough
    if caveats and len(spoken) < max_chars - 70:
        spoken += " Note: this reflects eight weeks of data and excludes unmeasured factors."
    return spoken


def transcribe_audio_bytes(audio_bytes: bytes, mime_type: str = "audio/wav") -> tuple[str, str]:
    """
    Optionally transcribe recorded audio via Gemini REST API when GEMINI_API_KEY
    or ANALYST_API_KEY is configured. Returns (transcript, status_message).
    Never invents or fakes a transcript when unconfigured.
    """
    api_key, model = analyst._get_llm_config()
    if not api_key:
        return "", "No GEMINI_API_KEY / ANALYST_API_KEY configured. Use the zero-key Browser Mic widget below or type your question."
    if not audio_bytes:
        return "", "No audio bytes received."
    b64 = base64.b64encode(audio_bytes).decode("ascii")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = json.dumps({
        "contents": [{
            "parts": [
                {"text": "Transcribe this short business analytics question verbatim. Return ONLY the plain text transcript."},
                {"inline_data": {"mime_type": mime_type, "data": b64}},
            ]
        }],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 200},
    }).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        return text, "ok"
    except Exception as exc:
        return "", f"Audio transcription failed ({type(exc).__name__}). Please edit/type your question instead."


def _safe_js_json(text: str) -> str:
    """Safely encode text for embedding inside an inline <script> block (prevents </script> breakout)."""
    return json.dumps(str(text)).replace("</", "<\\/")


def render_browser_tts_html(spoken_text: str, rate: float = 1.0, widget_id: str = "tts_0") -> str:
    """Self-contained Speak / Stop Web Speech API player (zero external deps, XSS-safe)."""
    safe_txt = _safe_js_json(spoken_text)
    safe_id = re.sub(r"[^a-zA-Z0-9_]", "", widget_id)
    r_val = max(0.75, min(1.5, float(rate)))
    return f"""
    <div style="font-family:Arial,sans-serif;display:flex;align-items:center;gap:8px;padding:4px 0;">
      <button id="play_{safe_id}" style="background:#0072B2;color:#fff;border:none;border-radius:6px;padding:5px 12px;cursor:pointer;font-size:12px;">🔊 Listen</button>
      <button id="stop_{safe_id}" style="background:#64748B;color:#fff;border:none;border-radius:6px;padding:5px 10px;cursor:pointer;font-size:12px;">⏹ Stop</button>
      <span id="msg_{safe_id}" style="font-size:11px;color:#475569;"></span>
    </div>
    <script>
      (function() {{
        const text = {safe_txt};
        const msg = document.getElementById("msg_{safe_id}");
        document.getElementById("play_{safe_id}").onclick = function() {{
          if (!("speechSynthesis" in window)) {{
            msg.textContent = "Speech synthesis not supported in this browser.";
            return;
          }}
          window.speechSynthesis.cancel();
          const u = new SpeechSynthesisUtterance(text);
          u.lang = "en-IN";
          u.rate = {r_val:.2f};
          msg.textContent = "Speaking...";
          u.onend = () => {{ msg.textContent = "Done."; }};
          u.onerror = () => {{ msg.textContent = "Audio playback unavailable."; }};
          window.speechSynthesis.speak(u);
        }};
        document.getElementById("stop_{safe_id}").onclick = function() {{
          if ("speechSynthesis" in window) window.speechSynthesis.cancel();
          msg.textContent = "Stopped.";
        }};
      }})();
    </script>
    """


def render_browser_stt_html(lang: str = "en-IN") -> str:
    """Zero-key Web Speech API live microphone widget with Copy Transcript button."""
    safe_lang = _safe_js_json(lang if lang in ("en-IN", "en-US") else "en-IN")
    return f"""
    <div style="font-family:Arial,sans-serif;border:1px solid #cbd5e1;border-radius:8px;padding:10px;background:#f8fafc;">
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
        <button id="mic_start" style="background:#D55E00;color:#fff;border:none;border-radius:6px;padding:5px 12px;cursor:pointer;font-size:12px;">🎙️ Start Mic</button>
        <button id="mic_stop" style="background:#64748B;color:#fff;border:none;border-radius:6px;padding:5px 10px;cursor:pointer;font-size:12px;">Stop</button>
        <button id="mic_copy" style="background:#009E73;color:#fff;border:none;border-radius:6px;padding:5px 10px;cursor:pointer;font-size:12px;">Copy Transcript</button>
        <span id="mic_status" style="font-size:11px;color:#475569;">Ready (Chrome / Edge recommended)</span>
      </div>
      <textarea id="mic_out" rows="2" placeholder="Spoken question will appear here — copy & paste into the chat box below."
        style="width:100%;box-sizing:border-box;border:1px solid #cbd5e1;border-radius:4px;padding:6px;font-size:12px;"></textarea>
    </div>
    <script>
      (function() {{
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        const st = document.getElementById("mic_status");
        const out = document.getElementById("mic_out");
        let rec = null;
        document.getElementById("mic_start").onclick = function() {{
          if (!SR) {{ st.textContent = "Browser mic unavailable (use Chrome/Edge or text input)."; return; }}
          rec = new SR();
          rec.lang = {safe_lang};
          rec.interimResults = true;
          rec.onstart = () => {{ st.textContent = "Listening..."; }};
          rec.onresult = (e) => {{
            let t = "";
            for (let i = 0; i < e.results.length; i++) t += e.results[i][0].transcript;
            out.value = t;
          }};
          rec.onerror = (e) => {{ st.textContent = "Mic error: " + e.error; }};
          rec.onend = () => {{ st.textContent = "Finished — copy transcript to chat."; }};
          rec.start();
        }};
        document.getElementById("mic_stop").onclick = function() {{ if (rec) rec.stop(); }};
        document.getElementById("mic_copy").onclick = function() {{
          out.select();
          if (navigator.clipboard) navigator.clipboard.writeText(out.value);
          st.textContent = "Copied! Paste into chat input.";
        }};
      }})();
    </script>
    """


def ask_voice_analyst(
    con: duckdb.DuckDBPyConnection,
    transcript: str,
    filter_where: str | None = None,
    context: actx.ConversationContext | None = None,
    force_local: bool = False,
) -> tuple[analyst.AnalystResponse, str]:
    """Route a voice transcript through the exact verified AI Analyst pipeline."""
    resp = analyst.answer_question(con, transcript, filter_where=filter_where, force_local=force_local, context=context)
    spoken = format_for_speech(resp.answer_md, resp.caveats)
    return resp, spoken

import os
import time
import subprocess
import shlex
import google.generativeai as genai
from flask import Flask, request, render_template, jsonify
from dotenv import load_dotenv
from werkzeug.utils import secure_filename

from access import (
    init_access,
    login_required,
    get_current_user,
    ensure_quota,
    charge_quota,
    log_job,
    extract_units,
)

load_dotenv()

app = Flask(__name__)
init_access(app)

# --- Gemini ---
try:
    genai.configure(api_key=os.environ["GEMINI_API_KEY"])
except KeyError:
    print("\nERROR: The GEMINI_API_KEY environment variable is not set.")
    exit(1)

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
# app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # optional

# ---------- helpers ----------
def _has_ffmpeg() -> bool:
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return True
    except Exception:
        return False

def _convert_to_wav(src_path: str) -> str:
    """
    Convert any audio (e.g., WebM/Opus) to WAV (PCM 16-bit) using ffmpeg.
    Returns path to new WAV file. Raises RuntimeError on failure.
    """
    base, _ = os.path.splitext(src_path)
    out_path = base + ".wav"
    cmd = f'ffmpeg -y -i {shlex.quote(src_path)} -vn -acodec pcm_s16le -ac 1 -ar 16000 {shlex.quote(out_path)}'
    proc = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0 or not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        raise RuntimeError(f"ffmpeg conversion failed: {proc.stderr.decode(errors='ignore')[:500]}")
    return out_path

def _prepare_audio_for_gemini(saved_path: str) -> tuple[str, list[str]]:
    """
    Given a saved upload path, return (path_to_upload, temp_files_to_cleanup).
    If file seems to be webm/unknown, convert to WAV (if ffmpeg available).
    """
    ext = os.path.splitext(saved_path)[1].lower()
    temps = []
    if ext in {".wav", ".mp3", ".m4a", ".aac", ".flac"}:
        return saved_path, temps

    # Likely a browser recording (e.g., .webm)
    if _has_ffmpeg():
        try:
            wav_path = _convert_to_wav(saved_path)
            temps.append(wav_path)
            return wav_path, temps
        except Exception as conv_err:
            # Fall back to original, but it may fail at Gemini. We surface the conversion error for debugging.
            raise RuntimeError(
                "Your recording looks like a WebM/Opus file and conversion to WAV failed. "
                "Details: " + str(conv_err)
            )
    else:
        raise RuntimeError(
            "This recording format is not directly supported by Gemini. "
            "Please install ffmpeg (e.g., `brew install ffmpeg`) or upload WAV/MP3/M4A."
        )

def _wait_until_active(gemini_file, timeout_sec: int = 25):
    start = time.time()
    while True:
        f = genai.get_file(gemini_file.name)
        state = getattr(f, "state", None)
        state_name = getattr(state, "name", str(state))
        if state_name == "ACTIVE":
            return
        if state_name == "FAILED":
            err = getattr(f, "error", None)
            msg = getattr(err, "message", "File processing failed")
            raise RuntimeError(f"Gemini file failed to process: {msg}")
        if time.time() - start > timeout_sec:
            raise TimeoutError("Timed out waiting for Gemini to activate the uploaded file.")
        time.sleep(0.6)

# ---------- routes ----------
@app.route("/")
def index():
    me = get_current_user()
    return render_template("index.html", me=me)

@app.route("/transcribe", methods=["POST"])
@login_required
def transcribe_audio():
    me = get_current_user()
    units = extract_units(request)
    ensure_quota(me, units)

    if "audio_file" not in request.files:
        return jsonify({"error": "No audio file part in the request"}), 400
    f = request.files["audio_file"]
    if f.filename == "":
        return jsonify({"error": "No file selected for uploading"}), 400

    filename = secure_filename(f.filename or "upload.bin")
    saved_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    f.save(saved_path)

    language = request.form.get("language", "auto-detect")
    speakers = request.form.get("speakers", "1")
    topic = request.form.get("topic", "a general conversation")

    prompt = (
        f"Transcribe this audio file. "
        f"The primary language is {language}. "
        f"The audio contains {speakers} speaker(s). "
        f"The topic of the conversation is: {topic}."
    )

    gemini_file = None
    extra_paths = []
    try:
        # Prepare compatible audio
        upload_path, extra_paths = _prepare_audio_for_gemini(saved_path)

        # Upload to Gemini (specifying mime can help, but it's optional with WAV)
        # For WAV you can omit; if you want: mime_type="audio/wav"
        gemini_file = genai.upload_file(path=upload_path)

        # Wait until ACTIVE
        _wait_until_active(gemini_file, timeout_sec=30)

        # Transcribe
        model = genai.GenerativeModel(model_name="gemini-1.5-flash")
        response = model.generate_content([prompt, gemini_file])

        # Charge quota + log
        charge_quota(me, units)
        log_job(me, units, model_name="gemini-1.5-flash", language=language, status="ok")

        return jsonify({
            "transcription": getattr(response, "text", "") or "",
            "consumed_units": units,
            "remaining_today": max(0, me.daily_limit - me.used_today),
            "remaining_month": max(0, me.monthly_limit - me.used_month),
            "user": me.username,
        })

    except Exception as e:
        # Log failure (do not charge)
        try:
            log_job(me, units, model_name="gemini-1.5-flash", language=language, status="failed")
        except Exception:
            pass
        return jsonify({"error": str(e)}), 500

    finally:
        # Cleanup local temp files
        for p in [saved_path] + extra_paths:
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
        # Cleanup remote file
        if gemini_file is not None:
            try:
                genai.delete_file(gemini_file.name)
            except Exception:
                pass

if __name__ == "__main__":
    app.run(debug=True, port=5001)

# import os
# import hmac
# import hashlib
# import logging
# import requests
# from pathlib import Path
# from typing import Optional
# from flask import Flask, request, jsonify, abort
# from datetime import datetime

# # Optional DB - SQLAlchemy
# from sqlalchemy import create_engine, Table, Column, String, Text, MetaData, DateTime
# from sqlalchemy.exc import SQLAlchemyError

# # Whisper (local)
# import whisper

# # -------------------------
# # CONFIG
# # -------------------------
# DOWNLOAD_DIR = Path(os.environ.get("DOWNLOAD_DIR", "downloaded_interviews"))
# DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# HEYGEN_API_KEY = os.environ.get("HEYGEN_API_KEY", "")               # optional, not used to receive webhook but may be used for other API calls
# HEYGEN_WEBHOOK_SECRET = os.environ.get("HEYGEN_WEBHOOK_SECRET", "") # required for verifying webhook signature

# # Optional database URL, e.g. postgresql+psycopg2://user:pass@host:port/dbname
# DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
# SAVE_TO_DB = bool(DATABASE_URL)

# # Whisper model choice: "small", "base", "medium", "large" (make sure model is available locally or will be downloaded)
# WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")

# # Networking / requests
# DOWNLOAD_TIMEOUT = int(os.environ.get("DOWNLOAD_TIMEOUT", "60"))  # seconds per request
# CHUNK_SIZE = 8192

# # Set up logging
# logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
# logger = logging.getLogger("heygen-webhook-server")

# # -------------------------
# # FLASK APP
# # -------------------------
# app = Flask(__name__)

# # -------------------------
# # OPTIONAL: DATABASE SETUP (SQLAlchemy)
# # -------------------------
# engine = None
# transcripts_table = None
# if SAVE_TO_DB:
#     try:
#         engine = create_engine(DATABASE_URL, future=True)
#         metadata = MetaData()
#         transcripts_table = Table(
#             "heygen_transcripts",
#             metadata,
#             Column("video_id", String(128), primary_key=True),
#             Column("video_path", String(1024)),
#             Column("transcript_path", String(1024)),
#             Column("transcript_text", Text),
#             Column("created_at", DateTime, default=datetime.utcnow),
#         )
#         metadata.create_all(engine)
#         logger.info("Database connection established and table ensured.")
#     except Exception as e:
#         logger.exception("Failed to initialize DB. Disabling SAVE_TO_DB. Error: %s", e)
#         SAVE_TO_DB = False

# # -------------------------
# # HELPER: verify HMAC signature from HeyGen webhook
# # -------------------------
# def verify_signature(request_body: bytes, header_signature: Optional[str], secret: str) -> bool:
#     """
#     Verify the HMAC-SHA256 signature from HeyGen.
#     - request_body: raw request.data bytes
#     - header_signature: the signature string from header (expected hex or prefixed, adapt below)
#     - secret: the shared webhook secret
#     Returns True if signatures match.
#     """
#     if not secret:
#         logger.warning("No HEYGEN_WEBHOOK_SECRET configured; skipping signature verification (NOT recommended in production).")
#         return False if header_signature else True

#     if not header_signature:
#         logger.warning("No signature provided in headers.")
#         return False

#     # Many webhooks prefix signature like "sha256=..." or just a hex. Adjust depending on HeyGen's format.
#     sig = header_signature
#     # Remove known prefix if present
#     if sig.startswith("sha256="):
#         sig = sig.split("=", 1)[1]

#     computed = hmac.new(secret.encode("utf-8"), request_body, hashlib.sha256).hexdigest()
#     # Use constant time comparison
#     return hmac.compare_digest(computed, sig)


# # -------------------------
# # HELPER: download video
# # -------------------------
# def download_video(video_url: str, video_id: str, download_dir: Path = DOWNLOAD_DIR) -> Optional[Path]:
#     """Download remote video to local path. Returns Path or None on failure."""
#     try:
#         local_path = download_dir / f"{video_id}.mp4"
#         logger.info("Downloading video %s -> %s", video_url, local_path)
#         with requests.get(video_url, stream=True, timeout=DOWNLOAD_TIMEOUT) as r:
#             r.raise_for_status()
#             with open(local_path, "wb") as f:
#                 for chunk in r.iter_content(chunk_size=CHUNK_SIZE):
#                     if chunk:
#                         f.write(chunk)
#         logger.info("Downloaded video to %s", local_path)
#         return local_path
#     except Exception as e:
#         logger.exception("Failed to download video: %s", e)
#         return None


# # -------------------------
# # HELPER: transcribe video using Whisper
# # -------------------------
# _whisper_model = None
# def get_whisper_model():
#     global _whisper_model
#     if _whisper_model is None:
#         logger.info("Loading whisper model: %s (this may take time)...", WHISPER_MODEL)
#         _whisper_model = whisper.load_model(WHISPER_MODEL)
#         logger.info("Whisper model loaded.")
#     return _whisper_model

# def transcribe_video(file_path: Path, language: str = "en") -> str:
#     """Transcribe the provided video file using Whisper. Returns the transcript text."""
#     try:
#         model = get_whisper_model()
#         logger.info("Transcribing file: %s", file_path)
#         # fp16 False is safer on CPU-only machines
#         result = model.transcribe(str(file_path), fp16=False, language=language)
#         transcript = result.get("text", "")
#         logger.info("Transcription complete (length=%d chars).", len(transcript))
#         return transcript
#     except Exception as e:
#         logger.exception("Whisper transcription failed: %s", e)
#         return f"TRANSCRIPTION_ERROR: {e}"


# # -------------------------
# # HELPER: save transcript file & optionally insert into DB
# # -------------------------
# def save_transcript_to_file(video_id: str, transcript_text: str, download_dir: Path = DOWNLOAD_DIR) -> Path:
#     transcript_path = download_dir / f"{video_id}_transcript.txt"
#     transcript_path.write_text(transcript_text, encoding="utf-8")
#     logger.info("Saved transcript to %s", transcript_path)
#     return transcript_path

# def insert_transcript_to_db(video_id: str, video_path: str, transcript_path: str, transcript_text: str):
#     if not SAVE_TO_DB or transcripts_table is None or engine is None:
#         logger.debug("Database saving disabled or not configured.")
#         return
#     try:
#         with engine.connect() as conn:
#             ins = transcripts_table.insert().values(
#                 video_id=video_id,
#                 video_path=str(video_path),
#                 transcript_path=str(transcript_path),
#                 transcript_text=transcript_text,
#                 created_at=datetime.utcnow()
#             )
#             conn.execute(ins)
#             conn.commit()
#             logger.info("Inserted transcript metadata into DB for video_id=%s", video_id)
#     except SQLAlchemyError as e:
#         logger.exception("Failed to insert into DB: %s", e)


# # -------------------------
# # WEBHOOK ROUTE
# # -------------------------
# @app.route("/heygen-webhook", methods=["POST"])
# def heygen_webhook():
#     """
#     Endpoint to receive HeyGen webhook events.
#     Expects JSON body like:
#     {
#       "event_type": "avatar_video.success",
#       "video_id": "abc123",
#       "data": {
#         "video_url": "https://..."
#       },
#       ...
#     }
#     """
#     try:
#         # raw body for signature validation
#         raw_body = request.get_data()  # bytes
#         header_sig = request.headers.get("X-HeyGen-Signature") or request.headers.get("x-heygen-signature")

#         # Verify signature if configured (recommended)
#         if HEYGEN_WEBHOOK_SECRET:
#             ok = verify_signature(raw_body, header_sig, HEYGEN_WEBHOOK_SECRET)
#             if not ok:
#                 logger.warning("Signature verification failed. Header sig: %s", header_sig)
#                 return jsonify({"error": "Invalid signature"}), 401
#         else:
#             # If secret not set, warn but continue in development
#             logger.warning("HEYGEN_WEBHOOK_SECRET not set. Webhook requests are not verified. (Set it in production!)")

#         payload = request.get_json(force=True, silent=False)
#         event_type = payload.get("event_type")
#         logger.info("Received event_type=%s", event_type)

#         # Only process completed video events
#         if event_type != "avatar_video.success":
#             logger.info("Ignoring non-success event: %s", event_type)
#             return jsonify({"message": f"Event type {event_type} ignored."}), 200

#         video_id = payload.get("video_id")
#         video_url = payload.get("data", {}).get("video_url")
#         if not video_id or not video_url:
#             logger.error("Missing video_id or video_url in payload.")
#             return jsonify({"error": "video_id or video_url missing in payload"}), 400

#         # Step 1: Download the video
#         local_video_path = download_video(video_url, video_id)
#         if local_video_path is None:
#             return jsonify({"error": "Failed to download video"}), 500

#         # Step 2: Transcribe
#         transcript_text = transcribe_video(local_video_path)

#         # Step 3: Save transcript to file
#         transcript_path = save_transcript_to_file(video_id, transcript_text)

#         # Step 4: Optionally persist metadata in DB
#         if SAVE_TO_DB:
#             try:
#                 insert_transcript_to_db(video_id, str(local_video_path), str(transcript_path), transcript_text)
#             except Exception:
#                 logger.exception("DB insert failed (continuing)")

#         # Return success response
#         return jsonify({
#             "status": "success",
#             "video_id": video_id,
#             "transcript_path": str(transcript_path)
#         }), 200

#     except Exception as e:
#         logger.exception("Unexpected exception in webhook handler: %s", e)
#         return jsonify({"error": "Internal server error"}), 500


# # -------------------------
# # HEALTH CHECK
# # -------------------------
# @app.route("/health", methods=["GET"])
# def health():
#     return jsonify({"status": "ok", "time": datetime.utcnow().isoformat()}), 200


# # -------------------------
# # RUN
# # -------------------------
# if __name__ == "__main__":
#     # Real deployments should use a WSGI server (gunicorn/uvicorn)
#     port = int(os.environ.get("PORT", 5000))
#     debug = os.environ.get("FLASK_DEBUG", "false").lower() in ("1", "true", "yes")
#     logger.info("Starting Flask app on port %d (debug=%s)", port, debug)
#     app.run(host="0.0.0.0", port=port, debug=debug)
import os
import requests
import json
import whisper
from flask import Flask, request, jsonify
from werkzeug.utils import secure_filename
from fpdf import FPDF

# Create Flask app
app = Flask(__name__)

# --- Configuration (REPLACE WITH YOUR KEYS) ---
HEYGEN_API_KEY = os.environ.get("HEYGEN_API_KEY", "YOUR_HEYGEN_API_KEY")
HEYGEN_WEBHOOK_SECRET = os.environ.get("HEYGEN_WEBHOOK_SECRET", "YOUR_HEYGEN_SECRET")
# --- Configuration End ---

DOWNLOAD_DIR = "downloaded_interviews"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# Allowed video extensions for uploads
ALLOWED_EXTENSIONS = {"mp4", "mov", "mkv", "avi", "webm"}

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

# --- 1. DOWNLOAD VIDEO FUNCTION (for HeyGen webhook) ---
def download_video(video_url, video_id):
    """Downloads the MP4 file from the provided URL."""
    file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")
    try:
        print(f"Downloading video from {video_url}...")
        response = requests.get(video_url, stream=True)
        response.raise_for_status()
        with open(file_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        print(f"Download complete: {file_path}")
        return file_path
    except Exception as e:
        print(f"Error downloading video {video_id}: {e}")
        return None

# --- 2. TRANSCRIBE VIDEO FUNCTION (OpenAI Whisper) ---
def transcribe_video(file_path):
    """Transcribes the video file using the local Whisper model."""
    try:
        # Load the small model for good speed/accuracy trade-off. Use 'medium' for better results.
        model = whisper.load_model("small")
        print(f"Starting transcription for {file_path}...")
        
        # Transcribe the audio from the video file
        result = model.transcribe(file_path, fp16=False, language="en")
        
        transcript = result["text"]
        print("Transcription complete.")
        return transcript
    except Exception as e:
        print(f"Error during transcription: {e}")
        return f"TRANSCRIPTION_ERROR: {e}"

# --- 3. SAVE TRANSCRIPT AS PDF ---
def save_transcript_as_pdf(transcript_text, video_id):
    """Saves transcript text as a PDF file and returns PDF path."""
    pdf_path = os.path.join(DOWNLOAD_DIR, f"{video_id}_transcript.pdf")

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Arial", size=12)

    # Simple line wrapping
    # (For English text this is usually fine; for complex unicode you may need another lib.)
    for line in transcript_text.split("\n"):
        pdf.multi_cell(0, 10, line)

    pdf.output(pdf_path)
    print(f"Transcript PDF saved to: {pdf_path}")
    return pdf_path

# --- 4. WEBHOOK RECEIVER ENDPOINT (existing HeyGen flow, unchanged) ---
@app.route("/heygen-webhook", methods=["POST"])
def heygen_webhook():
    """Receives the HeyGen webhook and triggers the automation."""
    
    # 🚨 NOTE: For production, you MUST verify the request signature using the HEYGEN_WEBHOOK_SECRET
    # and the X-HeyGen-Signature header for security! (Code omitted for brevity)
    
    try:
        data = request.json
        event_type = data.get("event_type")

        # We only care about successful video completion events
        if event_type != "avatar_video.success":
            return jsonify({"message": f"Event type {event_type} ignored."}), 200

        print(f"--- Received successful event for video: {data.get('video_id')} ---")

        # Extract necessary data from the HeyGen payload
        video_id = data.get("video_id")
        video_url = data.get("data", {}).get("video_url")
        
        if not video_url:
            print(f"Error: video_url not found in payload for {video_id}")
            return jsonify({"error": "Video URL missing in payload"}), 400

        # --- STEP 1: DOWNLOAD VIDEO ---
        local_video_path = download_video(video_url, video_id)
        if not local_video_path:
            return jsonify({"error": "Failed to download video"}), 500

        # --- STEP 2: TRANSCRIBE AUDIO ---
        transcript_text = transcribe_video(local_video_path)
        
        # --- STEP 3: STORE TRANSCRIPT AND METADATA ---

        # 3a. Save transcript to a local text file
        transcript_file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}_transcript.txt")
        with open(transcript_file_path, "w", encoding="utf-8") as f:
            f.write(transcript_text)
        print(f"Transcript saved to: {transcript_file_path}")

        # 3b. Also save as PDF
        transcript_pdf_path = save_transcript_as_pdf(transcript_text, video_id)

        # 3c. (Optional) Insert metadata into a PostgreSQL/MySQL database
        # insert_transcript_to_db(video_id, local_video_path, transcript_file_path, transcript_text)

        return jsonify({
            "status": "success",
            "video_id": video_id,
            "transcript_txt_path": transcript_file_path,
            "transcript_pdf_path": transcript_pdf_path
        }), 200

    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        return jsonify({"error": "Internal server error"}), 500

# --- 5. NEW: CANDIDATE VIDEO UPLOAD ENDPOINT ---
@app.route("/upload-video", methods=["POST"])
def upload_video():
    """
    Candidate uploads a video file here.
    We save it, run Whisper, and store the transcript as TXT + PDF.
    """
    try:
        if "file" not in request.files:
            return jsonify({"error": "No file part in the request"}), 400

        file = request.files["file"]
        if file.filename == "":
            return jsonify({"error": "No file selected"}), 400

        if not allowed_file(file.filename):
            return jsonify({"error": "Unsupported file type"}), 400

        # Secure filename and create a video_id from it
        filename = secure_filename(file.filename)
        video_id, _ext = os.path.splitext(filename)

        # Save uploaded file
        save_path = os.path.join(DOWNLOAD_DIR, filename)
        file.save(save_path)
        print(f"Uploaded video saved to: {save_path}")

        # Transcribe uploaded video
        transcript_text = transcribe_video(save_path)

        # Save transcript as TXT
        transcript_txt_path = os.path.join(DOWNLOAD_DIR, f"{video_id}_transcript.txt")
        with open(transcript_txt_path, "w", encoding="utf-8") as f:
            f.write(transcript_text)
        print(f"Transcript TXT saved to: {transcript_txt_path}")

        # Save transcript as PDF
        transcript_pdf_path = save_transcript_as_pdf(transcript_text, video_id)

        # You could also insert into DB here if needed
        # insert_transcript_to_db(video_id, save_path, transcript_txt_path, transcript_text)

        return jsonify({
            "status": "success",
            "video_id": video_id,
            "video_path": save_path,
            "transcript_txt_path": transcript_txt_path,
            "transcript_pdf_path": transcript_pdf_path
        }), 200

    except Exception as e:
        print(f"Error in /upload-video: {e}")
        return jsonify({"error": "Internal server error"}), 500

if __name__ == "__main__":
    # In a real environment, you'd use a production WSGI server (Gunicorn, Waitress, etc.)
    # The default port is 5000. You'll run ngrok/smee.io to expose this port.
    print("Flask app running. Expose port 5000 using ngrok/smee.io and register the public URL with HeyGen if needed.")
    app.run(port=5000, debug=True)

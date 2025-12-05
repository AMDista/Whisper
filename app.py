from flask import Flask, render_template, request, jsonify, send_file, send_from_directory
import os
import subprocess
import tempfile
from werkzeug.utils import secure_filename
from threading import Thread
import time
import torch

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-here'
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # 100MB max file size

# Directory configuration
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR = os.path.join(BASE_DIR, 'audio')
TRANS_DIR = os.path.join(BASE_DIR, 'transcricoes')

# Create directories if they don't exist
os.makedirs(AUDIO_DIR, exist_ok=True)
os.makedirs(TRANS_DIR, exist_ok=True)

# Automatic device detection (GPU/CPU)
def get_device():
    """Automatically detects if GPU is available"""
    if torch.cuda.is_available():
        return "cuda"
    elif hasattr(torch.backends, 'mps') and torch.backends.mps.is_available():
        return "mps"  # Apple Silicon
    else:
        return "cpu"

DEVICE = get_device()

# Supported formats
SUPPORTED_FORMATS = ["md", "csv", "txt", "srt"]
SUPPORTED_MODELS = ["tiny", "small", "medium", "large"]
ALLOWED_AUDIO_EXTENSIONS = {'wav', 'mp3', 'm4a', 'flac', 'ogg', 'aac', 'wma'}
ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'avi', 'mov', 'mkv', 'webm', 'flv', 'wmv', 'mpeg', 'mpg'}

def allowed_file(filename):
    if '.' not in filename:
        return False
    ext = filename.rsplit('.', 1)[1].lower()
    return ext in ALLOWED_AUDIO_EXTENSIONS or ext in ALLOWED_VIDEO_EXTENSIONS

def get_status_file(filename):
    """Returns the status file path"""
    name_base = os.path.splitext(filename)[0]
    return os.path.join(AUDIO_DIR, f"{name_base}.status")

def set_status(filename, status):
    """Sets the status of a file (pending, processing, done, error)"""
    status_file = get_status_file(filename)
    with open(status_file, 'w') as f:
        f.write(status)

def get_status(filename):
    """Gets the status of a file"""
    status_file = get_status_file(filename)
    if os.path.exists(status_file):
        with open(status_file, 'r') as f:
            return f.read().strip()
    return 'pending'

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': 'No file selected'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400

    if not allowed_file(file.filename):
        return jsonify({'error': 'File format not supported'}), 400

    try:
        filename = secure_filename(file.filename)
        filepath = os.path.join(AUDIO_DIR, filename)
        file.save(filepath)

        # Set initial status
        set_status(filename, 'pending')

        return jsonify({
            'success': True,
            'message': f'File "{filename}" uploaded successfully',
            'filename': filename
        })
    except Exception as e:
        return jsonify({'error': f'Error: {str(e)}'}), 500

@app.route('/transcribe', methods=['POST'])
def transcribe():
    data = request.json
    filename = data.get('filename')
    model = data.get('model', 'large')
    format_type = data.get('format', 'md')
    timestamps = data.get('timestamps', True)

    if not filename:
        return jsonify({'error': 'Filename not specified'}), 400

    if model not in SUPPORTED_MODELS:
        return jsonify({'error': f'Invalid model. Use: {SUPPORTED_MODELS}'}), 400

    if format_type not in SUPPORTED_FORMATS:
        return jsonify({'error': f'Invalid format. Use: {SUPPORTED_FORMATS}'}), 400

    audio_path = os.path.join(AUDIO_DIR, filename)
    if not os.path.exists(audio_path):
        return jsonify({'error': 'Audio file not found'}), 404

    try:
        # Set status as processing
        set_status(filename, 'processing')

        # Function to run transcription in background
        def run_transcription():
            name_base = os.path.splitext(filename)[0]
            output_path = os.path.join(TRANS_DIR, f"{name_base}.{format_type}")

            # Import and run Whisper
            import whisper
            import pandas as pd
            from datetime import timedelta

            try:
                # Load model and transcribe (uses automatically detected device)
                whisper_model = whisper.load_model(model, device=DEVICE)
                result = whisper_model.transcribe(audio_path, verbose=False)
                segments = result.get("segments", [])

                # Generate output file according to format
                if format_type == "txt":
                    with open(output_path, "w") as f:
                        for seg in segments:
                            text = seg["text"].strip()
                            if timestamps:
                                f.write(f"[{seg['start']:.2f}] {text}\n")
                            else:
                                f.write(f"{text}\n")

                elif format_type == "md":
                    with open(output_path, "w") as f:
                        for seg in segments:
                            text = seg["text"].strip()
                            if timestamps:
                                f.write(f"**[{seg['start']:.2f}]** {text}\n\n")
                            else:
                                f.write(f"{text}\n\n")

                elif format_type == "csv":
                    data_csv = [{"start": seg["start"], "end": seg["end"], "text": seg["text"]} for seg in segments]
                    df = pd.DataFrame(data_csv)

                    if timestamps:
                        df["start"] = df["start"].apply(lambda s: str(timedelta(seconds=int(s))))
                        df["end"] = df["end"].apply(lambda s: str(timedelta(seconds=int(s))))
                    else:
                        df = df[["text"]]

                    df.to_csv(output_path, index=False)

                elif format_type == "srt":
                    def format_time_srt(seconds):
                        hours = int(seconds // 3600)
                        minutes = int((seconds % 3600) // 60)
                        secs = int(seconds % 60)
                        millis = int((seconds - int(seconds)) * 1000)
                        return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"

                    with open(output_path, "w") as f:
                        for idx, seg in enumerate(segments, 1):
                            start = format_time_srt(seg['start'])
                            end = format_time_srt(seg['end'])
                            text = seg['text'].strip()
                            f.write(f"{idx}\n{start} --> {end}\n{text}\n\n")

                # Set status as done
                set_status(filename, 'done')

            except Exception as e:
                print(f"Transcription error: {str(e)}")
                set_status(filename, 'error')

        # Start transcription in background
        thread = Thread(target=run_transcription)
        thread.daemon = True
        thread.start()

        return jsonify({
            'success': True,
            'message': 'Transcription started. Use /status to check progress.'
        })

    except Exception as e:
        set_status(filename, 'error')
        return jsonify({'error': f'Error: {str(e)}'}), 500

@app.route('/status/<filename>')
def check_status(filename):
    """Checks the status of a transcription"""
    status = get_status(filename)
    name_base = os.path.splitext(filename)[0]

    # Check if transcription file exists
    transcription_exists = False
    for fmt in SUPPORTED_FORMATS:
        if os.path.exists(os.path.join(TRANS_DIR, f"{name_base}.{fmt}")):
            transcription_exists = True
            break

    return jsonify({
        'filename': filename,
        'status': status,
        'transcription_exists': transcription_exists
    })

@app.route('/download/<filename>')
def download_file(filename):
    try:
        filepath = os.path.join(TRANS_DIR, filename)
        if not os.path.exists(filepath):
            return jsonify({'error': 'File not found'}), 404

        return send_file(filepath, as_attachment=True, download_name=filename)

    except Exception as e:
        return jsonify({'error': f'Error: {str(e)}'}), 500

@app.route('/list')
def list_files():
    try:
        # List audio files
        audio_files = [f for f in os.listdir(AUDIO_DIR)
                      if allowed_file(f) and not f.endswith('.status')]

        # List transcription files
        trans_files = [f for f in os.listdir(TRANS_DIR)
                      if any(f.endswith(f'.{fmt}') for fmt in SUPPORTED_FORMATS)]

        # Combine with status
        files_with_status = []
        for audio_file in audio_files:
            status = get_status(audio_file)
            name_base = os.path.splitext(audio_file)[0]

            # Search for related transcriptions
            related_trans = [t for t in trans_files if t.startswith(name_base + '.')]

            files_with_status.append({
                'filename': audio_file,
                'status': status,
                'transcriptions': related_trans
            })

        return jsonify({
            'audio_files': files_with_status,
            'transcription_files': trans_files
        })

    except Exception as e:
        return jsonify({'error': f'Error: {str(e)}'}), 500

@app.route('/delete', methods=['POST'])
def delete_file():
    """Deletes audio file and its transcriptions"""
    data = request.json
    filename = data.get('filename')

    if not filename:
        return jsonify({'error': 'Filename not specified'}), 400

    try:
        name_base = os.path.splitext(filename)[0]

        # Remove audio file
        audio_path = os.path.join(AUDIO_DIR, filename)
        if os.path.exists(audio_path):
            os.remove(audio_path)

        # Remove status file
        status_file = get_status_file(filename)
        if os.path.exists(status_file):
            os.remove(status_file)

        # Remove related transcriptions
        for fmt in SUPPORTED_FORMATS:
            trans_path = os.path.join(TRANS_DIR, f"{name_base}.{fmt}")
            if os.path.exists(trans_path):
                os.remove(trans_path)

        return jsonify({'success': True, 'message': 'File deleted successfully'})

    except Exception as e:
        return jsonify({'error': f'Error: {str(e)}'}), 500

@app.route('/delete-transcription', methods=['POST'])
def delete_transcription():
    """Deletes only a specific transcription"""
    data = request.json
    filename = data.get('filename')

    if not filename:
        return jsonify({'error': 'Filename not specified'}), 400

    try:
        # Remove only the specific transcription file
        trans_path = os.path.join(TRANS_DIR, filename)

        if not os.path.exists(trans_path):
            return jsonify({'error': 'Transcription file not found'}), 404

        os.remove(trans_path)

        return jsonify({'success': True, 'message': f'Transcription "{filename}" deleted successfully'})

    except Exception as e:
        return jsonify({'error': f'Error: {str(e)}'}), 500

if __name__ == '__main__':
    print("========================================")
    print("  Whisper Transcription - Server")
    print("========================================")
    print(f"Audio directory: {AUDIO_DIR}")
    print(f"Transcriptions directory: {TRANS_DIR}")

    # Device information
    device_name = "CPU"
    if DEVICE == "cuda":
        device_name = f"CUDA GPU ({torch.cuda.get_device_name(0)})"
    elif DEVICE == "mps":
        device_name = "Apple Silicon GPU (MPS)"

    print(f"Device: {device_name}")
    print("========================================")
    print(f"Server: http://localhost:5002")
    print("========================================")
    app.run(debug=True, host='0.0.0.0', port=5002)

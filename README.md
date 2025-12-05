# Whisper Transcription

Audio and video transcription system using OpenAI Whisper with a modern web interface.

## Features

- Intuitive and responsive web interface
- Support for multiple audio formats (WAV, MP3, M4A, FLAC, OGG, AAC, WMA)
- Support for multiple video formats (MP4, AVI, MOV, MKV, WEBM, FLV, WMV, MPEG)
- Multiple file upload (up to 10 simultaneously)
- Drag & Drop for upload
- 4 Whisper models available (tiny, small, medium, large)
- 4 export formats (Markdown, TXT, CSV, SRT)
- Automatic GPU/CPU detection
- Light/dark theme
- Background processing
- Auto-status updates

## Requirements

- Python 3.8 or higher
- ffmpeg (for audio/video processing)

### Install ffmpeg

**Ubuntu/Debian:**
```bash
sudo apt update
sudo apt install ffmpeg
```

**macOS:**
```bash
brew install ffmpeg
```

**Windows:**
Download from [ffmpeg.org](https://ffmpeg.org/download.html)

## Installation

### 1. Clone the repository

```bash
git clone <repository-url>
cd whisper-github
```

### 2. Run the initialization script

```bash
chmod +x start.sh
./start.sh
```

The script will:
- Create Python virtual environment
- Install all dependencies
- Create necessary directories
- Start the Flask server

### 3. Access the application

Open your browser at: **http://localhost:5002**

## Manual Usage

If you prefer to run manually:

```bash
# Create virtual environment
python3 -m venv venv

# Activate virtual environment
source venv/bin/activate  # Linux/macOS
# or
venv\Scripts\activate  # Windows

# Install dependencies
pip install -r requirements.txt

# Run server
python3 app.py
```

## How to Use

1. **File Upload**
   - Drag files to the upload area or click to select
   - You can select up to 10 files at once
   - Click "Upload" to send

2. **Configure Transcription**
   - Choose the Whisper model (larger = more accurate but slower)
   - Select the desired output format
   - Enable/disable timestamps as needed

3. **Transcribe**
   - Select the files you want to transcribe using the checkboxes
   - Click "Transcribe Selected" or "Transcribe All"
   - Wait for processing (status is updated automatically)

4. **Download Transcriptions**
   - When completed, click the download buttons in the right column
   - Each format has its own button (MD, TXT, CSV, SRT)

## Whisper Models

| Model | Size | Speed | Accuracy | Recommended Use |
|--------|---------|------------|----------|-----------------|
| tiny   | ~75 MB  | Very fast | Basic | Quick tests |
| small  | ~244 MB | Fast     | Good    | General use |
| medium | ~769 MB | Moderate   | Very good | Good quality |
| large  | ~1.5 GB | Slow      | Excellent | Maximum accuracy |

## Output Formats

- **Markdown (.md)**: Formatting with bold timestamps
- **Text (.txt)**: Plain text with optional timestamps
- **CSV (.csv)**: Table with columns (start, end, text)
- **SRT (.srt)**: Standard subtitle format

## Hardware Detection

The system automatically detects available hardware:

- **CUDA (NVIDIA GPU)**: Used automatically if available
- **MPS (Apple Silicon)**: Used automatically on M1/M2/M3 Macs
- **CPU**: Fallback for systems without GPU

## Project Structure

```
whisper-github/
├── app.py              # Main Flask application
├── requirements.txt    # Python dependencies
├── start.sh           # Initialization script
├── .gitignore         # Files to ignore in Git
├── README.md          # This file
├── templates/         # HTML templates
│   └── index.html    # Web interface
├── static/           # Static files (empty, uses CDN)
├── audio/            # Audio/video files (created automatically)
└── transcricoes/     # Transcribed files (created automatically)
```

## Troubleshooting

### Memory error with large models

If you encounter memory errors:
- Use smaller models (tiny or small)
- Close other applications
- Consider using GPU if available

### Very slow transcription

- Check if GPU is being used (shown at server startup)
- Use smaller models
- Consider installing CUDA (NVIDIA) if you have a compatible GPU

### Port 5002 already in use

To use another port, edit [app.py](app.py) line 345:
```python
app.run(debug=True, host='0.0.0.0', port=5002)  # Change 5002 to another port
```

## Main Dependencies

- **Flask**: Web framework
- **openai-whisper**: Transcription engine
- **torch**: ML backend
- **pandas**: Data processing for CSV

## Contributing

Contributions are welcome! Please:
1. Fork the project
2. Create a branch for your feature
3. Commit your changes
4. Push to the branch
5. Open a Pull Request

## License

This project is open source and available under the MIT license.

## Credits

- [OpenAI Whisper](https://github.com/openai/whisper) - Transcription engine
- [Flask](https://flask.palletsprojects.com/) - Web framework
- [Bootstrap](https://getbootstrap.com/) - CSS framework
- [Font Awesome](https://fontawesome.com/) - Icons

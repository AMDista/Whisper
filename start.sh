#!/bin/bash

# Whisper initialization script
echo "=========================================="
echo "  Whisper Transcription"
echo "=========================================="
echo ""

# Project directory
PROJECT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$PROJECT_DIR"

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv

    if [ $? -ne 0 ]; then
        echo "Error creating virtual environment!"
        exit 1
    fi

    echo "Virtual environment created successfully!"
fi

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Check if dependencies are installed
if [ ! -f "venv/.dependencies_installed" ]; then
    echo "Installing dependencies..."
    pip install --upgrade pip
    pip install -r requirements.txt

    if [ $? -eq 0 ]; then
        touch venv/.dependencies_installed
        echo "Dependencies installed successfully!"
    else
        echo "Error installing dependencies!"
        exit 1
    fi
else
    echo "Dependencies already installed."
fi

# Create necessary directories
mkdir -p audio transcricoes

echo ""
echo "=========================================="
echo "  Starting Flask server..."
echo "=========================================="
echo ""
echo "Server available at: http://localhost:5002"
echo "Press Ctrl+C to stop the server"
echo ""

# Start server
python3 app.py

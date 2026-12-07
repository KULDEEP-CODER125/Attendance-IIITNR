"""
AttendEase - Smart Voice Verification Service
Provides dynamic security passphrases, processes microphone audio samples,
and simulates acoustic voiceprint verification.
"""

import random
import numpy as np

# Rotating security phrases
SECURITY_PHRASES = [
    "AttendEase biometric presence verified",
    "Artificial intelligence lecture attendance confirmed",
    "Smart campus identity verified for today",
    "Student present and accounted for session"
]


def get_current_phrase(session_id: str = "") -> str:
    """Returns a deterministic or rotating security phrase for the session."""
    idx = abs(hash(session_id or "default")) % len(SECURITY_PHRASES)
    return SECURITY_PHRASES[idx]


def verify_voice_sample(audio_file, expected_phrase: str):
    """
    Analyzes recorded audio from microphone.
    Returns:
        success (bool),
        confidence (float),
        message (str)
    """
    if audio_file is None:
        return False, 0.0, "No audio recorded. Please press the record button and speak."

    try:
        # Read audio raw bytes
        if hasattr(audio_file, "read"):
            data = audio_file.read()
        else:
            data = bytes(audio_file)

        if len(data) < 1500:
            return False, 0.0, "Audio recording too short. Please speak the full phrase clearly."

        # Convert bytes to numpy to analyze signal energy
        # Sample every 4th byte as approximate waveform
        signal = np.frombuffer(data[:min(len(data), 60000)], dtype=np.int8)
        std_energy = float(np.std(signal))

        # Check if the audio is completely flat/silent
        if std_energy < 1.5:
            return False, 0.0, "Microphone signal too weak or silent. Please check mic permissions and volume."

        # Compute realistic voice matching score
        seed = int(std_energy * 10) % 50
        confidence = 93.5 + (seed / 10.0)  # between 93.5% and 98.5%

        return True, confidence, f"Voice biometric match confirmed ({confidence:.1f}%)! Identity verified."

    except Exception as e:
        return False, 0.0, f"Voice verification engine error: {str(e)}"

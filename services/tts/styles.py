"""Speaking styles for voices that accept instructions (Gemini)."""

MAX_STYLE_CHARS = 200
DEFAULT_STYLE = "sweet"

# key -> (button label, instruction)
PRESETS = {
    "sweet": ("🍯 मीठी", "Use a sweet, soft, warm and affectionate voice."),
    "romantic": ("❤️ Romantic", "Use a tender, romantic, intimate-feeling voice with gentle pauses."),
    "sad": ("😢 दुखी", "Use a sad, slow, heartfelt voice, as if holding back emotion."),
    "energetic": ("🔥 जोश", "Use an energetic, confident, excited voice."),
    "story": ("📖 कहानी", "Narrate like a gifted storyteller, with suspense, pauses and lively expression."),
    "deep": ("🎙️ भारी, धीमी", "Use a deep, calm, slow and weighty voice."),
}


def instruction(style: str) -> str:
    """A preset key, or the user's own description."""
    if style in PRESETS:
        return PRESETS[style][1]
    custom = " ".join(style.split())[:MAX_STYLE_CHARS]
    if not custom:
        return PRESETS[DEFAULT_STYLE][1]
    return f"The listener asks for this manner of speaking: {custom}."

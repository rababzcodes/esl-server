"""Tag sizes. Fix these to match your real tags (see the tag spec sheet)."""

TAG_MODELS = {
    # name: (width px, height px, colors)
    "2.13": (250, 122, ("black", "white", "red")),
    "2.9": (296, 128, ("black", "white", "red")),
    "4.2": (400, 300, ("black", "white", "red")),
    "7.5": (800, 480, ("black", "white", "red")),
}


def size_of(model: str) -> tuple[int, int]:
    if model not in TAG_MODELS:
        raise ValueError(f"Unknown tag model '{model}'. Known: {', '.join(TAG_MODELS)}")
    w, h, _ = TAG_MODELS[model]
    return w, h

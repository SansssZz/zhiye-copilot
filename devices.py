"""Select the local Qwen backend without importing torch in preview mode."""


def select_device(preference, cuda, mps):
    available = {"cuda": cuda, "mps": mps, "cpu": True}
    key = preference.strip().lower()
    if key == "auto":
        return next(name for name, ok in available.items() if ok)
    if not available.get(key):
        raise ValueError(f"KB_DEVICE={key!r} unavailable. Use auto or cpu.")
    return key

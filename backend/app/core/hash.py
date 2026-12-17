from hashlib import sha256


def hash_content(content: str) -> str:
    return sha256(content.encode("utf-8")).hexdigest()

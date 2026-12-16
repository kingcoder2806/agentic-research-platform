"""Token counting with the same tokenizer the embedding model uses."""

from functools import lru_cache

import tiktoken

# text-embedding-3-* models use the cl100k_base encoding.
ENCODING_NAME = "cl100k_base"


@lru_cache
def get_encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding(ENCODING_NAME)


def count_tokens(text: str) -> int:
    return len(get_encoding().encode(text))

"""Semantic search and similarity services."""

import logging
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)

# Global model instance for sentence transformers (lazy-loaded)
_semantic_model = None
# Distinct texts and ordered lists are cached without a measured OOM, but the
# maps previously grew for the life of the process. Caps evict the oldest
# entries; a miss recomputes the same embedding.
_MAX_SINGLE_TEXT_EMBEDDINGS = 512
_MAX_LIST_EMBEDDINGS = 128
_single_text_embedding_cache: OrderedDict[str, Any] = OrderedDict()
_list_embedding_cache: OrderedDict[tuple[str, ...], Any] = OrderedDict()


def get_semantic_model():
    """Lazy-load the sentence transformer model."""
    global _semantic_model
    if _semantic_model is None:
        try:
            import torch
            from sentence_transformers import SentenceTransformer

            logger.info(
                "semantic_model_load_start",
                extra={"event": "semantic", "action": "model_load", "model": "all-MiniLM-L6-v2"},
            )

            # Explicitly set device to avoid meta tensor issues
            device = "cuda" if torch.cuda.is_available() else "cpu"

            _semantic_model = SentenceTransformer("all-MiniLM-L6-v2", device=device)

            # Verify model is on correct device and not meta
            try:
                _ = next(_semantic_model.parameters()).device
            except RuntimeError as e:
                if "meta" in str(e).lower():
                    logger.warning(
                        "semantic_model_meta_reload",
                        extra={"event": "semantic", "action": "model_reload", "device": "cpu"},
                    )
                    _semantic_model = SentenceTransformer("all-MiniLM-L6-v2", device="cpu")

            logger.info(
                "semantic_model_loaded",
                extra={"event": "semantic", "action": "model_load", "device": device},
            )
        except ImportError:
            raise ImportError(
                "sentence-transformers library not installed. Install it with: pip install sentence-transformers"
            ) from None
    return _semantic_model


def semantic_search(
    query_text: str, objects_list: list[dict[str, Any]], n: int | None = None
) -> dict[str, list[dict[str, Any]]]:
    """
    Perform semantic similarity search.

    Args:
        query_text: Query text to search for
        objects_list: List of objects to search through
        n: Optional number of top results to return

    Returns:
        Dict with 'results' list containing objects with scores and ranks

    Raises:
        ValueError: If inputs are invalid
        ImportError: If required libraries are not available
    """
    if not query_text:
        raise ValueError("Missing 'text' field in request body")

    if not objects_list:
        raise ValueError("Missing or invalid 'objects' field (must be a list)")

    if len(objects_list) == 0:
        return {"results": []}

    # Validate and convert n to integer if provided
    if n is not None:
        try:
            n = int(n)
            if n < 1:
                raise ValueError("'n' must be a positive integer")
        except (ValueError, TypeError) as exc:
            raise ValueError("'n' must be a valid integer or None") from exc

    # Load the model
    model = get_semantic_model()

    # Import util for cosine similarity
    from sentence_transformers import util

    logger.info(
        "semantic_search",
        extra={
            "event": "semantic",
            "action": "search",
            "objects_count": len(objects_list),
            "n": n,
        },
    )

    # Prepare the data for matching
    doc_texts = []
    for obj in objects_list:
        # Build text representation from common fields
        text_parts = []

        # Try common field names
        for field in ["category", "source_quote", "tangent", "title", "summary", "content"]:
            if field in obj:
                text_parts.append(str(obj[field]))

        # If no common fields found, convert entire object to string
        if not text_parts:
            text_parts = [str(v) for v in obj.values() if isinstance(v, (str, int, float))]

        doc_text = " ".join(text_parts) if text_parts else str(obj)
        doc_texts.append(doc_text)

    # Generate embeddings (cached for repeated queries/doc sets)
    query_embedding = _encode_single_cached(model, query_text)
    doc_embeddings = _encode_list_cached(model, doc_texts)

    # Calculate cosine similarity
    cosine_scores = util.cos_sim(query_embedding, doc_embeddings)[0]

    # Get scores as list and pair with indices
    scores_with_indices = [(float(cosine_scores[i].item()), i) for i in range(len(objects_list))]

    # Sort by score (descending)
    scores_with_indices.sort(reverse=True, key=lambda x: x[0])

    # Get top N results
    if n is not None:
        scores_with_indices = scores_with_indices[:n]

    # Build response
    results = []
    for rank, (score, idx) in enumerate(scores_with_indices, start=1):
        results.append(
            {
                "object": objects_list[idx],
                "score": round(score, 4),
                "rank": rank,
            }
        )

    return {"results": results}


def find_best_match(needle: object, haystack: object) -> dict[str, Any]:
    """
    Find the best matching document using semantic similarity.

    Args:
        needle: The search text to find
        haystack: List of documents to search through

    Returns:
        Dict with best_match, index, and score

    Raises:
        ValueError: If inputs are invalid
        ImportError: If required libraries are not available
    """
    if not isinstance(needle, str) or not needle:
        raise ValueError("Missing or invalid 'needle' field (must be a string)")

    if not isinstance(haystack, list) or not haystack:
        raise ValueError("Missing or invalid 'haystack' field (must be a list)")

    # Convert all haystack items to strings
    haystack_strings = [str(doc) for doc in haystack]

    # Filter out empty strings
    if not any(haystack_strings):
        raise ValueError("All haystack items are empty")

    # Load the model
    model = get_semantic_model()

    # Import util for cosine similarity
    from sentence_transformers import util

    logger.info(
        "semantic_needle",
        extra={
            "event": "semantic",
            "action": "needle",
            "haystack_len": len(haystack_strings),
        },
    )

    # Generate embeddings (cached for repeated queries/doc sets)
    needle_embedding = _encode_single_cached(model, needle)
    haystack_embeddings = _encode_list_cached(model, haystack_strings)

    # Calculate cosine similarity
    cosine_scores = util.cos_sim(needle_embedding, haystack_embeddings)[0]

    # Find the best match (highest score)
    best_score = float(cosine_scores[0].item())
    best_index = 0

    for i in range(1, len(haystack_strings)):
        score = float(cosine_scores[i].item())
        if score > best_score:
            best_score = score
            best_index = i

    return {
        "best_match": haystack_strings[best_index],
        "index": best_index,
        "score": round(best_score, 4),
    }


def _cache_get(cache: OrderedDict[Any, Any], key: Any) -> Any | None:
    if key not in cache:
        return None
    cache.move_to_end(key)
    return cache[key]


def _cache_put(cache: OrderedDict[Any, Any], key: Any, value: Any, limit: int) -> None:
    cache[key] = value
    cache.move_to_end(key)
    bounded = max(1, limit)
    while len(cache) > bounded:
        cache.popitem(last=False)


def _encode_single_cached(model: Any, text: str) -> Any:
    """Encode one string and reuse embedding across repeated calls."""
    cached = _cache_get(_single_text_embedding_cache, text)
    if cached is not None:
        return cached
    embedding = model.encode(text, convert_to_tensor=True)
    _cache_put(_single_text_embedding_cache, text, embedding, _MAX_SINGLE_TEXT_EMBEDDINGS)
    return embedding


def _encode_list_cached(model: Any, texts: list[str]) -> Any:
    """Encode list of strings and cache by exact ordered tuple."""
    key = tuple(texts)
    cached = _cache_get(_list_embedding_cache, key)
    if cached is not None:
        return cached
    embeddings = model.encode(texts, convert_to_tensor=True)
    _cache_put(_list_embedding_cache, key, embeddings, _MAX_LIST_EMBEDDINGS)
    return embeddings

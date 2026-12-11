def paginate(items, page, size):
    """Return the items on page `page` (1-based), `size` items per page."""
    if size < 1:
        raise ValueError("size must be positive")
    if page < 1:
        raise ValueError("page must be >= 1")
    start = (page - 1) * size
    return items[start:start + size]

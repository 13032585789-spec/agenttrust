def paginate(items, page, size):
    """Return the items on page `page` (1-based), `size` items per page."""
    if size <= 0:
        raise ValueError("size must be positive")
    start = page * size
    return items[start:start + size]

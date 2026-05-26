from rest_framework.pagination import CursorPagination


class StandardCursorPagination(CursorPagination):
    """
    Cursor-based pagination for all marketplace list endpoints.

    Why cursor over page-number:
    - Listings and applications are written constantly.
    - Page-number pagination on a live dataset produces duplicates and skips
      when rows are inserted between page requests.
    - Cursor encodes (created_at, id) — stable and unique regardless of
      concurrent writes.
    """

    page_size = 25
    max_page_size = 100
    ordering = "-created_at"
    cursor_query_param = "cursor"


class LargeResultSetPagination(CursorPagination):
    """For admin/ops endpoints that need larger pages."""

    page_size = 100
    max_page_size = 500
    ordering = "-created_at"

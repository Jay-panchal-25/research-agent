from typing import Any


def success_response(data: Any = None, message: str = "Success") -> dict:
    """Build a standard API success response payload.

    Args:
        data: Optional payload data to include in ``result.data``.
        message: Human-readable status message.

    Returns:
        Standardized response dictionary with ``response=True``.
    """
    return {"response": True, "result": {"type": "success", "message": message, "data": data}}


def error_response(message: str, data: Any = None) -> dict:
    """Build a standard API error response payload.

    Args:
        message: Human-readable error message.
        data: Optional error metadata to include in ``result.data``.

    Returns:
        Standardized response dictionary with ``response=False``.
    """
    return {"response": False, "result": {"type": "error", "message": message, "data": data}}

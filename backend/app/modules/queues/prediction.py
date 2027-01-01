"""Provide prediction application functionality."""


def predict_wait_time(
    waiting_count: int,
    serving_count: int,
    estimated_service_minutes: int,
) -> int:
    """
    Estimate the wait for a new student joining at the back.

    This is a baseline prediction using the configured average
    service duration. It is not a trained machine-learning model.
    """

    values = {
        "waiting_count": waiting_count,
        "serving_count": serving_count,
        "estimated_service_minutes": estimated_service_minutes,
    }

    for field, value in values.items():
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{field} must be an integer.")

    if waiting_count < 0 or serving_count < 0:
        raise ValueError("Queue counts cannot be negative.")

    if estimated_service_minutes < 1:
        raise ValueError("Service time must be at least 1 minute.")

    people_ahead = waiting_count + serving_count

    return people_ahead * estimated_service_minutes

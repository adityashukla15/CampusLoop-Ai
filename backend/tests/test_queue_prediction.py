import pytest

from app.modules.queues.prediction import predict_wait_time


def test_predict_wait_time_with_waiting_and_serving_students():
    assert predict_wait_time(4, 1, 5) == 25


def test_predict_wait_time_with_only_waiting_students():
    assert predict_wait_time(3, 0, 4) == 12


def test_predict_wait_time_with_empty_queue():
    assert predict_wait_time(0, 0, 5) == 0


def test_predict_wait_time_with_only_serving_student():
    assert predict_wait_time(0, 1, 5) == 5


def test_predict_wait_time_rejects_negative_waiting_count():
    with pytest.raises(ValueError):
        predict_wait_time(-1, 0, 5)


def test_predict_wait_time_rejects_negative_serving_count():
    with pytest.raises(ValueError):
        predict_wait_time(0, -1, 5)


def test_predict_wait_time_rejects_zero_service_time():
    with pytest.raises(ValueError):
        predict_wait_time(2, 0, 0)


@pytest.mark.parametrize("value", [1.5, "2", True, None])
def test_predict_wait_time_rejects_non_integer_counts(value):
    with pytest.raises(TypeError):
        predict_wait_time(value, 0, 5)


def test_predict_wait_time_rejects_non_integer_service_time():
    with pytest.raises(TypeError):
        predict_wait_time(2, 0, 5.5)

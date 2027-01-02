"""Define notification and device enums shared by models and schemas."""

from enum import Enum


class NotificationType(str, Enum):
    """Represent notification event types."""

    QUEUE_JOINED = "QUEUE_JOINED"
    QUEUE_SERVING = "QUEUE_SERVING"
    QUEUE_COMPLETED = "QUEUE_COMPLETED"
    QUEUE_CANCELLED = "QUEUE_CANCELLED"
    QUEUE_APPROACHING = "QUEUE_APPROACHING"
    QUEUE_DELAYED = "QUEUE_DELAYED"
    QUEUE_OVERLOADED = "QUEUE_OVERLOADED"
    SYSTEM = "SYSTEM"


class DevicePlatform(str, Enum):
    """Represent supported device platforms."""

    ANDROID = "ANDROID"
    IOS = "IOS"
    WEB = "WEB"


class DeviceProvider(str, Enum):
    """Represent supported notification delivery providers."""

    FCM = "FCM"
    WEB_PUSH = "WEB_PUSH"

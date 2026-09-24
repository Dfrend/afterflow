from enum import Enum


class OrderStatus(str, Enum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    PAID = "PAID"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class AfterSalesType(str, Enum):
    REFUND = "REFUND"
    EXCHANGE = "EXCHANGE"
    RETURN_REFUND = "RETURN_REFUND"
    WARRANTY_SERVICE = "WARRANTY_SERVICE"


class WarrantyResolution(str, Enum):
    REPAIR = "REPAIR"
    REPLACEMENT = "REPLACEMENT"


class AfterSalesStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"

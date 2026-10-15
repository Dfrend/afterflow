import calendar
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from app.core.exceptions import (
    BusinessRuleViolation,
    DuplicateRequest,
    PermissionDenied,
    ResourceNotFound,
)
from app.models import AfterSalesCase, AfterSalesStatus, AfterSalesType, OrderStatus, WarrantyProvider
from app.repositories.after_sales import AfterSalesRepository
from app.schemas.after_sales import (
    AfterSalesCaseCreate,
    EligibilityDecision,
    EligibilityResult,
    WarrantyPeriodStatus,
)
from app.services.orders import OrderService
from app.services.products import ProductService


AUTO_RETURN_WINDOW = timedelta(days=7)
ORDINARY_AFTER_SALES_TYPES = frozenset(
    {
        AfterSalesType.REFUND,
        AfterSalesType.EXCHANGE,
        AfterSalesType.RETURN_REFUND,
    }
)
NON_REAPPLICABLE_CASE_STATUSES = frozenset(
    {
        AfterSalesStatus.PENDING,
        AfterSalesStatus.PROCESSING,
        AfterSalesStatus.COMPLETED,
    }
)
OPEN_CASE_STATUSES = frozenset(
    {AfterSalesStatus.PENDING, AfterSalesStatus.PROCESSING}
)
DELIVERED_ORDER_STATUSES = frozenset(
    {OrderStatus.DELIVERED, OrderStatus.COMPLETED}
)
EFFECTIVE_CASE_INDEX = "uq_after_sales_cases_order_item_effective"


def _as_utc(value: datetime) -> datetime:
    """Treat naive database/test datetimes as UTC; normalize aware values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _add_calendar_months(value: datetime, months: int) -> datetime:
    """Add calendar months, clamping to the target month's final day."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


class AfterSalesService:
    """Deterministic V1 after-sales eligibility rules."""

    def __init__(
        self,
        repository: AfterSalesRepository,
        order_service: OrderService,
        product_service: ProductService,
    ) -> None:
        self.repository = repository
        self.order_service = order_service
        self.product_service = product_service

    def list_user_cases(self, user_id: int) -> list[AfterSalesCase]:
        """Return the current user's cases with their product data loaded."""
        return self.repository.list_for_user(user_id)

    def list_open_cases_for_order_item(
        self,
        user_id: int,
        order_item_id: int,
    ) -> list[AfterSalesCase]:
        """Return pending or processing cases after checking order ownership."""
        item = self.repository.get_order_item(order_item_id)
        if item is None:
            raise ResourceNotFound(
                "订单商品项不存在",
                code="ORDER_ITEM_NOT_FOUND",
                details={"order_item_id": order_item_id},
            )
        self.order_service.get_user_order(item.order_id, user_id)
        return self.repository.list_cases_for_order_item_by_status(
            item.id,
            OPEN_CASE_STATUSES,
        )

    def get_user_case(self, case_id: int, user_id: int) -> AfterSalesCase:
        """Return one case only after verifying its owner."""
        case = self.repository.get_by_id(case_id)
        if case is None:
            raise ResourceNotFound(
                "售后记录不存在",
                code="AFTER_SALES_CASE_NOT_FOUND",
                details={"case_id": case_id},
            )
        if case.user_id != user_id:
            raise PermissionDenied(
                "无权访问该售后记录",
                code="AFTER_SALES_CASE_ACCESS_DENIED",
                details={"case_id": case_id},
            )
        return case

    def check_eligibility(
        self,
        user_id: int,
        order_item_id: int,
        after_sales_type: AfterSalesType = AfterSalesType.RETURN_REFUND,
        *,
        now: datetime | None = None,
    ) -> EligibilityResult:
        """Check deterministic ordinary and basic warranty eligibility.

        `now` is an optional clock seam for deterministic tests. Naive datetimes
        are interpreted as UTC, matching the application's persisted timestamps.
        """
        item = self.repository.get_order_item(order_item_id)
        if item is None:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="订单商品项不存在",
                warranty_period_status=(WarrantyPeriodStatus.UNKNOWN if after_sales_type == AfterSalesType.WARRANTY_SERVICE else None),
            )

        try:
            order = self.order_service.get_user_order(item.order_id, user_id)
        except ResourceNotFound:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="订单不存在，无法判断售后资格",
                warranty_period_status=(WarrantyPeriodStatus.UNKNOWN if after_sales_type == AfterSalesType.WARRANTY_SERVICE else None),
            )
        except PermissionDenied:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="无权申请该订单商品的售后",
                warranty_period_status=(WarrantyPeriodStatus.UNKNOWN if after_sales_type == AfterSalesType.WARRANTY_SERVICE else None),
            )

        has_effective_case = any(
            case.status in NON_REAPPLICABLE_CASE_STATUSES
            for case in self.repository.list_cases_for_order_item(item.id)
        )
        if after_sales_type == AfterSalesType.WARRANTY_SERVICE:
            result = self._check_warranty_eligibility(
                order.status,
                order.delivered_at,
                item.warranty_provider,
                item.warranty_months,
                now,
            )
            if has_effective_case:
                return result.model_copy(update={
                    "decision": EligibilityDecision.DENY,
                    "reason": "该商品已存在有效售后申请，不能重复申请",
                })
            return result

        if has_effective_case:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="该商品已存在有效售后申请，不能重复申请",
            )

        if after_sales_type in ORDINARY_AFTER_SALES_TYPES:
            return self._check_ordinary_eligibility(order.status, order.delivered_at, now)

        return EligibilityResult(
            decision=EligibilityDecision.MANUAL_REVIEW,
            reason="暂不支持该售后类型的自动资格判断",
        )

    def create_self_service_case(
        self,
        user_id: int,
        request: AfterSalesCaseCreate,
    ) -> AfterSalesCase:
        """Create an ordinary user application; manual review may remain pending."""
        if request.after_sales_type not in ORDINARY_AFTER_SALES_TYPES:
            raise BusinessRuleViolation(
                "普通自助入口不支持该售后类型",
                code="AFTER_SALES_TYPE_NOT_SELF_SERVICE",
            )
        return self._create_case(
            user_id,
            request.order_item_id,
            request.after_sales_type,
            request.reason,
            allow_manual_review=True,
        )

    def create_warranty_case(
        self,
        user_id: int,
        order_item_id: int,
        reason: str,
    ) -> AfterSalesCase:
        """Create a formal warranty request only after basic eligibility ALLOW."""
        reason = reason.strip()
        if not reason or len(reason) > 1000:
            raise BusinessRuleViolation(
                "质保原因长度必须为 1 至 1000 字符",
                code="INVALID_AFTER_SALES_REASON",
            )
        return self._create_case(
            user_id,
            order_item_id,
            AfterSalesType.WARRANTY_SERVICE,
            reason,
            allow_manual_review=False,
        )

    def _create_case(
        self,
        user_id: int,
        order_item_id: int,
        after_sales_type: AfterSalesType,
        reason: str,
        *,
        allow_manual_review: bool,
    ) -> AfterSalesCase:
        """Serialize ownership, eligibility and duplicate checks under one lock."""
        db = self.repository.db
        try:
            item = self.repository.get_order_item_for_update(order_item_id)
            if item is None:
                raise ResourceNotFound(
                    "订单商品项不存在",
                    code="ORDER_ITEM_NOT_FOUND",
                    details={"order_item_id": order_item_id},
                )

            # Reuse the established ownership and Product service boundaries.
            self.order_service.get_user_order(item.order_id, user_id)
            if after_sales_type in ORDINARY_AFTER_SALES_TYPES:
                self.product_service.get_product(item.product_id)

            eligibility = self.check_eligibility(
                user_id=user_id,
                order_item_id=item.id,
                after_sales_type=after_sales_type,
            )
            if eligibility.decision == EligibilityDecision.DENY or (
                eligibility.decision == EligibilityDecision.MANUAL_REVIEW
                and not allow_manual_review
            ):
                if self.repository.list_effective_cases_for_order_item(item.id):
                    raise DuplicateRequest(
                        "该订单商品已有有效售后申请",
                        code="DUPLICATE_AFTER_SALES_CASE",
                        details={"order_item_id": item.id},
                    )
                raise BusinessRuleViolation(
                    eligibility.reason,
                    code="AFTER_SALES_NOT_ELIGIBLE",
                    details={"order_item_id": item.id},
                )

            # The lock serializes this check with competing requests. The
            # partial unique index is the final guard for any other writer.
            if self.repository.list_effective_cases_for_order_item(item.id):
                raise DuplicateRequest(
                    "该订单商品已有有效售后申请",
                    code="DUPLICATE_AFTER_SALES_CASE",
                    details={"order_item_id": item.id},
                )

            case = AfterSalesCase(
                user_id=user_id,
                order_item_id=item.id,
                type=after_sales_type,
                reason=reason,
                status=AfterSalesStatus.PENDING,
                warranty_resolution=None,
            )
            self.repository.add_case(case)
            db.flush()
            db.commit()
            return case
        except IntegrityError as exc:
            db.rollback()
            if EFFECTIVE_CASE_INDEX in str(exc.orig):
                raise DuplicateRequest(
                    "该订单商品已有有效售后申请",
                    code="DUPLICATE_AFTER_SALES_CASE",
                    details={"order_item_id": order_item_id},
                ) from exc
            raise
        except Exception:
            db.rollback()
            raise


    @staticmethod
    def _check_ordinary_eligibility(
        order_status: OrderStatus,
        delivered_at: datetime | None,
        now: datetime | None,
    ) -> EligibilityResult:
        if order_status == OrderStatus.CANCELLED:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="已取消订单不支持普通售后",
            )

        if order_status not in DELIVERED_ORDER_STATUSES:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="该商品尚未签收，暂不支持普通退换货",
            )

        if delivered_at is None:
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="订单缺少签收时间，无法自动判断售后期限",
            )

        checked_at = _as_utc(now if now is not None else datetime.now(timezone.utc))
        signed_at = _as_utc(delivered_at)
        if signed_at > checked_at:
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="订单签收时间晚于当前时间，订单数据需人工核实",
            )

        if checked_at - signed_at <= AUTO_RETURN_WINDOW:
            return EligibilityResult(
                decision=EligibilityDecision.ALLOW,
                reason="订单签收未超过 7 天，允许进入普通售后流程",
            )

        return EligibilityResult(
            decision=EligibilityDecision.MANUAL_REVIEW,
            reason="订单签收已超过 7 天自动处理期限，请转人工审核",
        )

    @staticmethod
    def _check_warranty_eligibility(
        order_status: OrderStatus,
        delivered_at: datetime | None,
        warranty_provider: WarrantyProvider | None,
        warranty_months: int | None,
        now: datetime | None,
    ) -> EligibilityResult:
        unknown = WarrantyPeriodStatus.UNKNOWN
        if order_status == OrderStatus.CANCELLED:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="已取消订单不支持质保售后",
                warranty_period_status=unknown,
            )

        if order_status not in DELIVERED_ORDER_STATUSES:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="订单尚未签收，暂不能进入质保售后流程",
                warranty_period_status=unknown,
            )

        if delivered_at is None:
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="订单缺少签收时间，无法确定质保起算日期",
                warranty_period_status=unknown,
            )

        if warranty_provider is None:
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="订单项未记录质保责任主体，需人工核实",
                warranty_period_status=unknown,
            )
        if warranty_provider == WarrantyProvider.NONE:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="订单项未记录可用的长期质保服务",
                warranty_period_status=WarrantyPeriodStatus.EXPIRED,
                warranty_expires_at=_as_utc(delivered_at),
            )
        if warranty_months is None:
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="订单项未记录基础质保期限，需人工核实",
                warranty_period_status=unknown,
            )
        if warranty_months < 0:
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="订单项质保期限数据无效，需人工核实",
                warranty_period_status=unknown,
            )
        if warranty_months == 0:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="订单项记录的基础质保期限为 0 个月，不在质保期内",
                warranty_period_status=WarrantyPeriodStatus.EXPIRED,
                warranty_expires_at=_as_utc(delivered_at),
            )

        checked_at = _as_utc(now if now is not None else datetime.now(timezone.utc))
        warranty_start = _as_utc(delivered_at)
        if warranty_start > checked_at:
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="订单签收时间晚于当前时间，需人工核实订单数据",
                warranty_period_status=unknown,
            )

        try:
            warranty_expires_at = _add_calendar_months(
                warranty_start,
                warranty_months,
            )
        except (OverflowError, ValueError):
            return EligibilityResult(
                decision=EligibilityDecision.MANUAL_REVIEW,
                reason="商品质保期限超出自动计算范围，需人工核实",
                warranty_period_status=unknown,
            )

        if checked_at >= warranty_expires_at:
            return EligibilityResult(
                decision=EligibilityDecision.DENY,
                reason="商品基础质保期已到期",
                warranty_period_status=WarrantyPeriodStatus.EXPIRED,
                warranty_expires_at=warranty_expires_at,
            )

        return EligibilityResult(
            decision=EligibilityDecision.ALLOW,
            reason="商品仍在基础质保期内，可进入质保售后流程；故障范围仍需核实",
            warranty_period_status=WarrantyPeriodStatus.ACTIVE,
            warranty_expires_at=warranty_expires_at,
        )

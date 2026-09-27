import { Tag } from "antd";
import type { AfterSalesStatus, AfterSalesType, WarrantyResolution } from "../types/api";

const typeLabels: Record<AfterSalesType, string> = {
  REFUND: "退款",
  EXCHANGE: "换货",
  RETURN_REFUND: "退货退款",
  WARRANTY_SERVICE: "质保服务",
};

const statusLabels: Record<AfterSalesStatus, string> = {
  PENDING: "待处理",
  PROCESSING: "处理中",
  COMPLETED: "已完成",
  REJECTED: "已拒绝",
  CANCELLED: "已取消",
};

export function afterSalesTypeLabel(type: AfterSalesType): string {
  return typeLabels[type];
}

export function afterSalesStatusLabel(
  type: AfterSalesType,
  status: AfterSalesStatus,
  resolution: WarrantyResolution | null,
): string {
  if (type === "WARRANTY_SERVICE") {
    if (status === "PENDING") return "等待人工审核";
    if (status === "PROCESSING" && resolution === "REPAIR") return "处理中 · 已决定进入维修处理";
    if (status === "PROCESSING" && resolution === "REPLACEMENT") return "处理中 · 已决定进入换新处理";
    if (status === "REJECTED") return "质保申请未通过";
  }
  return statusLabels[status];
}

export function AfterSalesStatusTag({
  type,
  status,
  resolution,
}: {
  type: AfterSalesType;
  status: AfterSalesStatus;
  resolution: WarrantyResolution | null;
}) {
  const color = status === "COMPLETED" ? "green" : status === "REJECTED" ? "red" : status === "PROCESSING" ? "blue" : "default";
  return <Tag color={color}>{afterSalesStatusLabel(type, status, resolution)}</Tag>;
}

export function warrantyResolutionLabel(resolution: WarrantyResolution): string {
  return resolution === "REPAIR" ? "维修处理" : "换新处理";
}

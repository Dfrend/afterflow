import { Alert, Card, Descriptions, Tag } from "antd";
import { Link, useParams } from "react-router-dom";
import { useIdentity } from "../../app/identity-context";
import { AfterSalesStatusTag, afterSalesTypeLabel, warrantyResolutionLabel } from "../../components/AfterSalesLabels";
import { QueryState } from "../../components/QueryState";
import { useAfterSalesCase } from "../../hooks/queries";

function formatDate(value: string | null) {
  return value ? new Date(value).toLocaleString("zh-CN") : "—";
}

function formatMoney(value: number | string | null) {
  if (value === null) return "—";
  const amount = Number(value);
  return Number.isFinite(amount) ? `¥${amount.toFixed(2)}` : String(value);
}

export function AfterSalesDetailPage() {
  const { caseId: caseIdParam } = useParams();
  const value = Number(caseIdParam);
  const caseId = Number.isInteger(value) && value > 0 ? value : null;
  const { userId } = useIdentity();
  const caseQuery = useAfterSalesCase(userId, caseId, caseId !== null);
  const item = caseQuery.data?.order_item;

  return (
    <Card className="page-card" title="售后详情" extra={<Link to="/user/after-sales">返回售后记录</Link>}>
      {caseId === null ? (
        <Alert type="error" showIcon message="售后编号无效" />
      ) : (
        <QueryState loading={caseQuery.isPending} error={caseQuery.error} onRetry={() => void caseQuery.refetch()}>
          {caseQuery.data ? (
            <>
              {caseQuery.data.type === "WARRANTY_SERVICE" && caseQuery.data.status === "PROCESSING" ? (
                <Alert
                  showIcon
                  type="info"
                  className="section-gap"
                  message={caseQuery.data.warranty_resolution
                    ? `已决定进入${warrantyResolutionLabel(caseQuery.data.warranty_resolution)}，当前仍处于处理中。`
                    : "质保申请正在处理中。"}
                />
              ) : null}
              <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }}>
                <Descriptions.Item label="Case ID">{caseQuery.data.id}</Descriptions.Item>
                <Descriptions.Item label="用户 ID">{caseQuery.data.user_id}</Descriptions.Item>
                <Descriptions.Item label="订单商品 ID">{caseQuery.data.order_item_id}</Descriptions.Item>
                <Descriptions.Item label="售后类型">{afterSalesTypeLabel(caseQuery.data.type)}</Descriptions.Item>
                <Descriptions.Item label="状态">
                  <AfterSalesStatusTag
                    type={caseQuery.data.type}
                    status={caseQuery.data.status}
                    resolution={caseQuery.data.warranty_resolution}
                  />
                </Descriptions.Item>
                <Descriptions.Item label="退款金额">{formatMoney(caseQuery.data.refund_amount)}</Descriptions.Item>
                <Descriptions.Item label="原因" span={3}>{caseQuery.data.reason}</Descriptions.Item>
                <Descriptions.Item label="质保处理方向">
                  {caseQuery.data.warranty_resolution
                    ? <Tag>{warrantyResolutionLabel(caseQuery.data.warranty_resolution)}</Tag>
                    : "—"}
                </Descriptions.Item>
                <Descriptions.Item label="创建时间">{formatDate(caseQuery.data.created_at)}</Descriptions.Item>
                <Descriptions.Item label="更新时间">{formatDate(caseQuery.data.updated_at)}</Descriptions.Item>
              </Descriptions>
              {item ? (
                <Descriptions bordered title="关联商品" className="section-gap" column={{ xs: 1, sm: 2, lg: 3 }}>
                  <Descriptions.Item label="商品名称">{item.product.name}</Descriptions.Item>
                  <Descriptions.Item label="品牌">{item.product.brand || "—"}</Descriptions.Item>
                  <Descriptions.Item label="型号">{item.product.model || "—"}</Descriptions.Item>
                  <Descriptions.Item label="商品 ID">{item.product.id}</Descriptions.Item>
                  <Descriptions.Item label="数量">{item.quantity}</Descriptions.Item>
                  <Descriptions.Item label="单价">{formatMoney(item.unit_price)}</Descriptions.Item>
                  <Descriptions.Item label="质保月份">{item.product.warranty_months ?? "—"}</Descriptions.Item>
                </Descriptions>
              ) : null}
            </>
          ) : null}
        </QueryState>
      )}
    </Card>
  );
}

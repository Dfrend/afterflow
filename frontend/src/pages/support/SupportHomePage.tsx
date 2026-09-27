import { Card, Typography } from "antd";
import { Link } from "react-router-dom";

export function SupportHomePage() {
  return (
    <Card className="page-card" title="客服工作台">
      <Typography.Paragraph type="secondary">
        查看待接单工单，并处理当前由你接管的会话。
      </Typography.Paragraph>
      <Link to="/support/handoffs">打开 Handoff 工作台</Link>
    </Card>
  );
}

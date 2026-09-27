import { Card, Space, Typography } from "antd";
import { Link } from "react-router-dom";

export function UserHomePage() {
  return (
    <Card className="page-card" title="用户服务">
      <Typography.Paragraph type="secondary">
        用户身份与后端订单接口已连接。选择一个入口继续。
      </Typography.Paragraph>
      <Space direction="vertical">
        <Link to="/user/orders">我的订单</Link>
        <Link to="/user/after-sales">售后记录</Link>
        <Link to="/user/support">智能客服</Link>
      </Space>
    </Card>
  );
}

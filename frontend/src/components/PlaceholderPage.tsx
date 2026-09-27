import { Card, Typography } from "antd";

interface PlaceholderPageProps {
  title: string;
  description: string;
}

export function PlaceholderPage({ title, description }: PlaceholderPageProps) {
  return (
    <Card className="page-card" title={title}>
      <Typography.Paragraph type="secondary">{description}</Typography.Paragraph>
      <Typography.Text>
        当前阶段仅提供前端工程与接口连接验证，此页面的业务功能尚未实现。
      </Typography.Text>
    </Card>
  );
}

import { Button, Result } from "antd";
import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <Result
      status="404"
      title="页面不存在"
      extra={
        <Button type="primary">
          <Link to="/user">返回用户端</Link>
        </Button>
      }
    />
  );
}

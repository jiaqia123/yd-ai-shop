import { Link, useLocation } from "react-router-dom";
import { Button, Card, Empty } from "antd";

/**
 * 占位页：路由已经占好坑，但功能下一轮做。
 * 有它比没有强 —— 从别处点进来不会掉到 404 再被悄悄弹回首页，
 * 用户能明确看到"这里以后有什么"。
 */
export default function ComingSoon({ title }) {
  const location = useLocation();

  return (
    <div className="wrap">
      <Card size="small" title={title || "功能开发中"}>
        <Empty description={`${title || "这个页面"}下一轮做`}>
          <div className="page-tip" style={{ marginBottom: 12 }}>
            当前地址：<code>{location.pathname}</code>
          </div>
          <Link to="/home">
            <Button type="primary">回首页</Button>
          </Link>
        </Empty>
      </Card>
    </div>
  );
}

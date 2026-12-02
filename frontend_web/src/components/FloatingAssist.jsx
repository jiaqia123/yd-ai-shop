import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { CustomerServiceOutlined, RobotOutlined } from "@ant-design/icons";
import { GuideApi } from "../api/ai-guide";
import CustomerServicePanel from "./customer-service/CustomerServicePanel";
import "./floating-assist.css";

export default function FloatingAssist() {
  const navigate = useNavigate();
  const location = useLocation();
  const [enabled, setEnabled] = useState(false);
  const [service, setService] = useState(false);
  useEffect(() => { GuideApi.status().then((x) => setEnabled(x.enabled)).catch(() => {}); }, []);
  // 商品页/别的页面带 ?customer_service=1 过来时直接弹客服
  useEffect(() => { if (location.pathname === "/home" && new URLSearchParams(location.search).get("customer_service") === "1") setService(true); }, [location]);
  return <>
    <aside className="floating-assist" aria-label="商城助手">
      {enabled && <button onClick={() => navigate("/ai-guide")}><RobotOutlined /><span>AI购智能体</span></button>}
      <button id="customer-service" onClick={() => setService(true)}><CustomerServiceOutlined /><span>客服</span></button>
    </aside>
    {/* 原来是「客服渠道暂未配置」的 Modal 占位，现在是真正的 AI + 人工在线客服 */}
    <CustomerServicePanel open={service} onClose={() => setService(false)} />
  </>;
}

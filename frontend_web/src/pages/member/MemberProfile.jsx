import { useRef, useState } from "react";
import { App as AntApp, Input } from "antd";

import { MeApi, MemberApi, uploadAvatar } from "../../api";
import { useAuth } from "../../auth/AuthContext";

export default function MemberProfile() {
  const { user, patchUser } = useAuth();
  const { message } = AntApp.useApp();

  const [nickname, setNickname] = useState(user?.nickname || "");
  const [phone, setPhone] = useState(user?.phone || "");
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef(null);

  const [pwd, setPwd] = useState({ old: "", next: "", confirm: "" });
  const [changing, setChanging] = useState(false);

  async function saveProfile() {
    setSaving(true);
    try {
      // 只提交改过的字段：后端用 exclude_unset 判断"要不要动"，
      // 把没变的也一起传上去会让"清空手机号"和"不改手机号"分不出来
      const payload = {};
      if (nickname.trim() !== (user?.nickname || "")) payload.nickname = nickname.trim();
      if (phone.trim() !== (user?.phone || "")) payload.phone = phone.trim() || "";
      if (!Object.keys(payload).length) {
        message.info("没有修改任何内容");
        return;
      }
      const next = await MeApi.update(payload);
      patchUser(next);
      message.success("资料已更新");
    } catch {
      // 拦截器已提示（手机号重复等）
    } finally {
      setSaving(false);
    }
  }

  async function pickAvatar(e) {
    const file = e.target.files?.[0];
    e.target.value = ""; // 允许连续选同一个文件
    if (!file) return;

    if (!/^image\/(jpeg|png|gif|webp)$/.test(file.type)) {
      message.warning("只支持 jpg / png / gif / webp");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      message.warning("头像不能超过 5MB");
      return;
    }

    setUploading(true);
    try {
      // 先传到七牛拿 URL，再写回用户资料 —— 数据库里只存 URL
      const res = await uploadAvatar(file);
      const next = await MeApi.update({ avatar_url: res.url });
      patchUser(next);
      message.success("头像已更新");
    } catch {
      // 拦截器已提示
    } finally {
      setUploading(false);
    }
  }

  async function changePassword() {
    if (!pwd.old) return message.warning("请输入原密码");
    if (pwd.next.length < 6) return message.warning("新密码至少 6 位");
    if (pwd.next !== pwd.confirm) return message.warning("两次输入的新密码不一致");

    setChanging(true);
    try {
      await MemberApi.changePassword(pwd.old, pwd.next);
      setPwd({ old: "", next: "", confirm: "" });
      message.success("密码已修改，下次登录请用新密码");
    } catch {
      // 拦截器已提示（原密码不对等）
    } finally {
      setChanging(false);
    }
  }

  const name = user?.nickname || user?.username || "";

  return (
    <>
      <div className="card">
        <h3 className="card-title">基本资料</h3>

        <div className="form-row">
          <label>头像</label>
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            <span
              style={{
                width: 64,
                height: 64,
                borderRadius: "50%",
                overflow: "hidden",
                background: "var(--brand-soft)",
                color: "var(--brand)",
                display: "grid",
                placeItems: "center",
                fontSize: 22,
                fontWeight: 600,
              }}
            >
              {user?.avatar_url ? (
                <img
                  src={user.avatar_url}
                  alt={name}
                  style={{ width: "100%", height: "100%", objectFit: "cover" }}
                />
              ) : (
                name.slice(0, 1).toUpperCase()
              )}
            </span>
            <button
              type="button"
              className="btn-outline"
              disabled={uploading}
              onClick={() => fileRef.current?.click()}
            >
              {uploading ? "上传中…" : "更换头像"}
            </button>
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              hidden
              onChange={pickAvatar}
            />
            <span className="muted" style={{ fontSize: 12 }}>
              jpg / png / gif / webp，不超过 5MB
            </span>
          </div>
        </div>

        <div className="form-row">
          <label>用户名</label>
          <span className="muted">{user?.username}（不可修改）</span>
        </div>

        <div className="form-row">
          <label>昵称</label>
          <Input
            value={nickname}
            maxLength={50}
            placeholder="不填就显示用户名"
            onChange={(e) => setNickname(e.target.value)}
          />
        </div>

        <div className="form-row">
          <label>手机号</label>
          <Input
            value={phone}
            maxLength={11}
            placeholder="11 位手机号，可以留空"
            onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))}
          />
          <span className="hint">手机号全站唯一，被占用时会提示</span>
        </div>

        <div className="form-actions">
          <button type="button" className="btn-solid" disabled={saving} onClick={saveProfile}>
            保存资料
          </button>
        </div>
      </div>

      <div className="card">
        <h3 className="card-title">修改密码</h3>
        <p className="muted" style={{ marginTop: -6, fontSize: 12 }}>
          需要先验证原密码 —— 只凭登录态就能改密码的话，拿到一台没锁屏的电脑就能把号锁死。
        </p>

        <div className="form-row">
          <label>原密码</label>
          <Input.Password
            value={pwd.old}
            placeholder="当前使用的密码"
            onChange={(e) => setPwd({ ...pwd, old: e.target.value })}
          />
        </div>

        <div className="form-row">
          <label>新密码</label>
          <Input.Password
            value={pwd.next}
            placeholder="6-64 位"
            onChange={(e) => setPwd({ ...pwd, next: e.target.value })}
          />
        </div>

        <div className="form-row">
          <label>确认新密码</label>
          <Input.Password
            value={pwd.confirm}
            placeholder="再输一次"
            onChange={(e) => setPwd({ ...pwd, confirm: e.target.value })}
          />
        </div>

        <div className="form-actions">
          <button type="button" className="btn-solid" disabled={changing} onClick={changePassword}>
            修改密码
          </button>
        </div>
      </div>
    </>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { App as AntApp, Cascader, Empty, Input, Modal, Spin, Switch } from "antd";

import { AddressApi, ShopApi } from "../../api";

const EMPTY_FORM = {
  receiver: "",
  phone: "",
  path: [], // 省 / 市 / 区的 id 数组，Cascader 直接吃这个
  detail: "",
  tag: "家",
  is_default: false,
};
const TAGS = ["家", "公司", "学校"];

/** /regions/tree -> antd Cascader 的 options
 * 区划树有三层，但直辖市只有两层（省 → 区）、港澳台只有两层（省 → 市），
 * Cascader 允许深度不一致，所以这里不需要补齐"空层"。 */
function toOptions(nodes = []) {
  return nodes.map((n) => ({
    value: n.id,
    label: n.name,
    children: n.children?.length ? toOptions(n.children) : undefined,
  }));
}

export default function MemberAddress() {
  const { message, modal } = AntApp.useApp();

  const [list, setList] = useState([]);
  const [regions, setRegions] = useState([]);
  const [loading, setLoading] = useState(true);

  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await AddressApi.list();
      setList(res.items || []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    // 区划树只拉一次：它是只读基础数据，弹窗反复开关不用重复请求
    ShopApi.regionTree()
      .then((tree) => setRegions(tree || []))
      .catch(() => setRegions([]));
  }, [load]);

  const options = useMemo(() => toOptions(regions), [regions]);

  function openCreate() {
    setEditing(null);
    // 一个地址都没有时默认勾上"设为默认"，反正后端也会强制第一个为默认
    setForm({ ...EMPTY_FORM, is_default: list.length === 0 });
    setOpen(true);
  }

  function openEdit(row) {
    setEditing(row);
    setForm({
      receiver: row.receiver,
      phone: row.phone,
      // 市 / 区可能是空的（直辖市、港澳台），过滤掉 null 才是合法的 Cascader 值
      path: [row.province_id, row.city_id, row.district_id].filter(Boolean),
      detail: row.detail,
      tag: row.tag || "家",
      is_default: row.is_default,
    });
    setOpen(true);
  }

  async function save() {
    if (!form.receiver.trim()) return message.warning("请填写收货人");
    if (!/^1[3-9]\d{9}$/.test(form.phone)) return message.warning("请填写正确的手机号");
    if (!form.path.length) return message.warning("请选择所在地区");
    if (!form.detail.trim()) return message.warning("请填写详细地址");

    const [provinceId, cityId, districtId] = form.path;
    const payload = {
      receiver: form.receiver.trim(),
      phone: form.phone,
      province_id: provinceId,
      // 只有两级时，第二级就是区（直辖市）或市（港澳台），交给后端按层级判断
      city_id: cityId ?? null,
      district_id: districtId ?? null,
      detail: form.detail.trim(),
      tag: form.tag,
    };

    setSaving(true);
    try {
      if (editing) {
        await AddressApi.update(editing.id, payload);
        // 编辑里没有 is_default（后端故意不放），要改默认单独调一次
        if (form.is_default && !editing.is_default) {
          await AddressApi.setDefault(editing.id);
        }
        message.success("地址已保存");
      } else {
        await AddressApi.create({ ...payload, is_default: form.is_default });
        message.success("地址已新增");
      }
      setOpen(false);
      await load();
    } catch {
      // 拦截器已提示（区域被停用、层级不对等都会在这里弹出来）
    } finally {
      setSaving(false);
    }
  }

  async function setDefault(row) {
    if (row.is_default) return;
    try {
      await AddressApi.setDefault(row.id);
      message.success("已设为默认地址");
      await load();
    } catch {
      // 拦截器已提示
    }
  }

  function remove(row) {
    modal.confirm({
      title: "删除这个收货地址？",
      content: `${row.receiver} ${row.phone} · ${row.full_address}`,
      okText: "删除",
      cancelText: "取消",
      okButtonProps: { danger: true },
      onOk: async () => {
        const res = await AddressApi.remove(row.id);
        message.success(
          res.was_default && res.promoted_id ? "已删除，并自动把下一条设为默认" : "已删除"
        );
        await load();
      },
    });
  }

  return (
    <div className="card">
      <h3 className="card-title">
        收货地址
        <span className="muted" style={{ fontSize: 12, fontWeight: 400 }}>
          最多 20 个
        </span>
      </h3>

      {loading ? (
        <div className="page-loading">
          <Spin />
        </div>
      ) : (
        <div className="addr-list">
          {list.map((row) => (
            <div className={`addr-card${row.is_default ? " is-default" : ""}`} key={row.id}>
              <div className="addr-card-head">
                <b>{row.receiver}</b>
                <span className="phone">{row.phone}</span>
                {row.tag && <span className="badge">{row.tag}</span>}
                {row.is_default && <span className="badge brand">默认</span>}
              </div>
              <div className="addr-card-body">{row.full_address}</div>
              <div className="addr-card-foot">
                <button type="button" onClick={() => setDefault(row)}>
                  {row.is_default ? "已是默认" : "设为默认"}
                </button>
                <button type="button" onClick={() => openEdit(row)}>
                  编辑
                </button>
                <span className="spacer" />
                <button type="button" className="danger" onClick={() => remove(row)}>
                  删除
                </button>
              </div>
            </div>
          ))}

          <button type="button" className="addr-add" onClick={openCreate}>
            <span style={{ fontSize: 22, lineHeight: 1 }}>+</span>
            新增收货地址
          </button>
        </div>
      )}

      {!loading && list.length === 0 && (
        <Empty
          style={{ marginTop: 10 }}
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="还没有收货地址，加一个才能下单"
        />
      )}

      <Modal
        open={open}
        title={editing ? "编辑收货地址" : "新增收货地址"}
        okText="保存"
        cancelText="取消"
        confirmLoading={saving}
        onOk={save}
        onCancel={() => setOpen(false)}
        destroyOnClose
      >
        <div className="form-row">
          <label>收货人</label>
          <Input
            value={form.receiver}
            maxLength={50}
            placeholder="请填写收货人姓名"
            onChange={(e) => setForm({ ...form, receiver: e.target.value })}
          />
        </div>

        <div className="form-row">
          <label>手机号</label>
          <Input
            value={form.phone}
            maxLength={11}
            placeholder="11 位手机号"
            onChange={(e) =>
              setForm({ ...form, phone: e.target.value.replace(/\D/g, "") })
            }
          />
        </div>

        <div className="form-row">
          <label>所在地区</label>
          <Cascader
            options={options}
            value={form.path}
            placeholder="省 / 市 / 区"
            // changeOnSelect 关掉：必须一路选到最末一级，
            // 否则会提交一个"广东省"这种没有市区的地址，快递派送不了
            changeOnSelect={false}
            onChange={(value) => setForm({ ...form, path: value || [] })}
            // 数据量大，打开时用搜索更好找
            showSearch
          />
          <span className="hint">直辖市与港澳台只有两级，按实际层级选到不能再选为止</span>
        </div>

        <div className="form-row">
          <label>详细地址</label>
          <Input.TextArea
            value={form.detail}
            rows={2}
            maxLength={255}
            placeholder="街道、门牌号、楼栋单元"
            onChange={(e) => setForm({ ...form, detail: e.target.value })}
          />
        </div>

        <div className="form-row">
          <label>标签</label>
          <div style={{ display: "flex", gap: 8 }}>
            {TAGS.map((t) => (
              <button
                key={t}
                type="button"
                className={`btn-outline${form.tag === t ? " on" : ""}`}
                style={{ height: 30, padding: "0 16px", fontSize: 13 }}
                onClick={() => setForm({ ...form, tag: t })}
              >
                {t}
              </button>
            ))}
          </div>
        </div>

        <div className="form-row">
          <label>设为默认</label>
          <div>
            <Switch
              checked={form.is_default}
              onChange={(v) => setForm({ ...form, is_default: v })}
            />
            <span className="muted" style={{ marginLeft: 10, fontSize: 12 }}>
              开启后会把原来的默认地址取消掉
            </span>
          </div>
        </div>
      </Modal>
    </div>
  );
}

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { App as AntApp, Empty, Pagination, Spin } from "antd";

import { FavoriteApi } from "../../api";
import { track } from "../../track";
import { money } from "./order-status";

const PAGE_SIZE = 8;

export default function MemberFavorites() {
  const { message, modal } = AntApp.useApp();

  const [data, setData] = useState({ total: 0, items: [] });
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await FavoriteApi.list({ page, limit: PAGE_SIZE });
      setData(res || { total: 0, items: [] });
    } catch {
      setData({ total: 0, items: [] });
    } finally {
      setLoading(false);
    }
  }, [page]);

  useEffect(() => {
    load();
  }, [load]);

  async function remove(item) {
    modal.confirm({
      title: "取消收藏？",
      content: item.name,
      okText: "取消收藏",
      cancelText: "留着",
      okButtonProps: { danger: true },
      onOk: async () => {
        setBusy(item.goods_id);
        try {
          await FavoriteApi.remove(item.goods_id);
          // 会员中心里取消收藏也要记：详情页只记"收藏了"，这里的"反悔"同样影响漏斗
          track("favorite", { action: "remove", from: "member" }, item.goods_id);
          message.success("已取消收藏");
          // 删掉当前页最后一条时往前翻一页，避免停在空白页
          if (data.items.length === 1 && page > 1) {
            setPage(page - 1);
          } else {
            await load();
          }
        } finally {
          setBusy(null);
        }
      },
    });
  }

  function clearAll() {
    modal.confirm({
      title: "清空全部收藏？",
      content: "清空后无法恢复。",
      okText: "清空",
      cancelText: "取消",
      okButtonProps: { danger: true },
      onOk: async () => {
        await FavoriteApi.clear();
        message.success("收藏已清空");
        setPage(1);
        await load();
      },
    });
  }

  return (
    <div className="card">
      <h3 className="card-title">
        我的收藏
        <span className="muted" style={{ fontSize: 12, fontWeight: 400 }}>
          共 {data.total} 件
        </span>
        {data.total > 0 && (
          <button
            type="button"
            className="more"
            style={{ border: 0, background: "none", cursor: "pointer", font: "inherit" }}
            onClick={clearAll}
          >
            清空收藏
          </button>
        )}
      </h3>

      {loading ? (
        <div className="page-loading">
          <Spin />
        </div>
      ) : data.items.length === 0 ? (
        <Empty description="还没有收藏任何商品" image={Empty.PRESENTED_IMAGE_SIMPLE}>
          <Link className="btn-solid" to="/home">
            去逛逛
          </Link>
        </Empty>
      ) : (
        <>
          <div className="fav-grid">
            {data.items.map((item) => (
              <div className={`fav-card${item.is_valid ? "" : " invalid"}`} key={item.id}>
                <Link className="fav-cover" to={`/goods/${item.goods_id}`}>
                  {item.cover_url ? (
                    <img src={item.cover_url} alt={item.name} />
                  ) : (
                    <span className="badge" style={{ position: "absolute", top: 8, left: 8 }}>
                      暂无图片
                    </span>
                  )}
                  {!item.is_valid && <span className="fav-flag">{item.invalid_reason}</span>}
                </Link>
                <div className="fav-body">
                  <Link className="fav-name" to={`/goods/${item.goods_id}`}>
                    {item.name}
                  </Link>
                  <div className="fav-foot">
                    <span className="price">
                      <span className="yen">¥</span>
                      {money(item.price)}
                    </span>
                    <button
                      type="button"
                      className="fav-del"
                      disabled={busy === item.goods_id}
                      onClick={() => remove(item)}
                    >
                      取消收藏
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {data.total > PAGE_SIZE && (
            <div style={{ textAlign: "right", marginTop: 14 }}>
              <Pagination
                current={page}
                pageSize={PAGE_SIZE}
                total={data.total}
                showSizeChanger={false}
                onChange={setPage}
              />
            </div>
          )}
        </>
      )}
    </div>
  );
}

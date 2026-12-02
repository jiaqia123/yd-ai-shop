import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

import { CartApi, ShopApi } from "../api";
import { useAuth } from "../auth/AuthContext";

const ShopCtx = createContext(null);

/**
 * 商城级的共享数据：分类树 + 购物车角标。
 *
 * 为什么放到 Context 而不是每个页面自己拉：
 *   · 分类树在「顶栏导航 + 左侧全部分类 + 列表页筛选条」三处都要用，
 *     每页各请求一次会在切页时闪一下空白，也没必要重复打接口；
 *   · 购物车角标在顶栏，加购发生在首页/详情页 —— 需要跨页面刷新。
 *
 * ⚠️ 未登录时**不能**请求 /cart/count：那个接口要登录，401 会被 axios 拦截器
 *    当成"登录过期"，清掉本地态再跳登录页，逛商城逛一半被踢走。
 *    所以下面所有购物车请求都先判 user。
 */
export function ShopProvider({ children }) {
  const { user } = useAuth();

  const [tree, setTree] = useState([]);
  const [treeLoading, setTreeLoading] = useState(true);
  const [cartCount, setCartCount] = useState(0);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const reloadTree = useCallback(async () => {
    setTreeLoading(true);
    try {
      const data = await ShopApi.categoryTree();
      if (mounted.current) setTree(data || []);
    } catch {
      if (mounted.current) setTree([]);
    } finally {
      if (mounted.current) setTreeLoading(false);
    }
  }, []);

  useEffect(() => {
    reloadTree();
  }, [reloadTree]);

  const refreshCartCount = useCallback(async () => {
    if (!user) {
      setCartCount(0);
      return;
    }
    try {
      const res = await CartApi.count();
      if (mounted.current) setCartCount(res.count ?? 0);
    } catch {
      // 角标拉不到不值得打断用户，静默置 0（真正的错误拦截器已经提示过）
      if (mounted.current) setCartCount(0);
    }
  }, [user]);

  useEffect(() => {
    refreshCartCount();
  }, [refreshCartCount]);

  /** 加购/改数量/删除的接口都会回 count，直接写进来，省一次 /cart/count */
  const applyCount = useCallback((n) => {
    if (typeof n === "number") setCartCount(n);
  }, []);

  return (
    <ShopCtx.Provider
      value={{
        tree,
        treeLoading,
        reloadTree,
        cartCount,
        applyCount,
        refreshCartCount,
      }}
    >
      {children}
    </ShopCtx.Provider>
  );
}

export function useShop() {
  const ctx = useContext(ShopCtx);
  if (!ctx) throw new Error("useShop 必须在 ShopProvider 内使用");
  return ctx;
}

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { AuthApi } from "../api";
import { tokenStore } from "../api/client";

const AuthCtx = createContext(null);

/**
 * 登录态。localStorage 存一份（刷新不丢），内存里的 user 是唯一数据源。
 * 启动时用 /auth/me 校准一次：token 没过期但账号被冻结时，
 * 只信本地缓存会让人看到"已登录"，点什么都 403。
 *
 * 和后台那份的区别：这里不校验 role —— 管理员也能逛商城，
 * 要不要拦某个页面是页面自己的事，不是登录态的事。
 */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => tokenStore.user());
  const [checking, setChecking] = useState(() => Boolean(tokenStore.token()));
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    if (!tokenStore.token()) {
      setChecking(false);
      return;
    }
    AuthApi.me()
      .then((me) => {
        if (!mounted.current) return;
        tokenStore.save(null, me);
        setUser(me);
      })
      .catch(() => {
        // 401 时拦截器已经清态并跳登录，这里只需要把内存态也清掉
        if (!mounted.current) return;
        tokenStore.clear();
        setUser(null);
      })
      .finally(() => mounted.current && setChecking(false));

    return () => {
      mounted.current = false;
    };
  }, []);

  const login = useCallback(async (values) => {
    const res = await AuthApi.login(values);
    tokenStore.save(res.access_token, res.user);
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback(() => {
    tokenStore.clear();
    setUser(null);
  }, []);

  /** 局部更新用户信息（改昵称/头像后不用重新登录） */
  const patchUser = useCallback((patch) => {
    setUser((prev) => {
      const next = { ...prev, ...patch };
      tokenStore.save(null, next);
      return next;
    });
  }, []);

  return (
    <AuthCtx.Provider value={{ user, checking, login, logout, patchUser }}>
      {children}
    </AuthCtx.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthCtx);
  if (!ctx) throw new Error("useAuth 必须在 AuthProvider 内使用");
  return ctx;
}

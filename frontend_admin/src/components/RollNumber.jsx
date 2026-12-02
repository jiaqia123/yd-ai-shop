import { useEffect, useMemo, useRef } from "react";

// 每列 0-9 两轮：目标比起点小时（个位 9 → 5）要接着往上多转一圈，
// 只放一轮就没有位置可去，只能倒着往回滚。
const REEL = Array.from({ length: 20 }, (_, i) => i % 10);

/** 把 "13,420.00" 拆成滚轮：数字位是滚轮，逗号小数点是固定字符 */
function buildTokens(toText, fromText) {
  const toStr = String(toText);
  const fromDigits = String(fromText == null ? "" : fromText).replace(/\D/g, "");
  const offset = fromDigits.length - toStr.replace(/\D/g, "").length;

  let k = 0;
  return [...toStr].map((ch) => {
    if (ch >= "0" && ch <= "9") {
      const fi = offset + k;
      const start = fi >= 0 && fi < fromDigits.length ? Number(fromDigits[fi]) : 0;
      const target = Number(ch);
      k += 1;
      return {
        type: "digit",
        // 目标比起点小 → 多滚一圈，像里程表一样继续往上走，别倒着回头
        start,
        pos: target < start ? target + 10 : target,
      };
    }
    return { type: "fix", ch };
  });
}

/**
 * 里程表数字。
 * @param {string} value    要显示的数字文本，可带千分位与小数点
 * @param {string} previous 上一轮的值：刷新时从它开始滚，而不是每次归零重涨
 */
export default function RollNumber({ value, previous, className = "", style }) {
  const wrapRef = useRef(null);
  const tokens = useMemo(() => buildTokens(value, previous), [value, previous]);

  useEffect(() => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const reels = [...wrap.querySelectorAll(".roll-reel")];
    if (!reels.length) return;

    // 先无动画地停在起点
    reels.forEach((r) => {
      r.style.transition = "none";
      r.style.setProperty("--pos", r.dataset.start);
    });
    // 强制一次样式计算，否则下面恢复 transition 时起点会被合并掉（数字直接跳到终点）
    void wrap.offsetHeight;

    let raf2 = 0;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => {
        reels.forEach((r, i) => {
          // 低位先启动、高位后启动：收尾时看起来是从右往左依次停稳，和真里程表一致
          r.style.transition = "";
          r.style.transitionDelay = `${(reels.length - 1 - i) * 45}ms`;
          r.style.setProperty("--pos", r.dataset.pos);
        });
      });
    });

    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
    };
  }, [tokens]);

  return (
    <span className={`roll-num ${className}`} style={style} ref={wrapRef}>
      {tokens.map((t, i) =>
        t.type === "digit" ? (
          <span className="roll-col" key={i}>
            <span className="roll-reel" data-start={t.start} data-pos={t.pos}>
              {REEL.map((n, j) => (
                <i key={j}>{n}</i>
              ))}
            </span>
          </span>
        ) : (
          <span className="roll-fix" key={i}>
            {t.ch}
          </span>
        )
      )}
    </span>
  );
}

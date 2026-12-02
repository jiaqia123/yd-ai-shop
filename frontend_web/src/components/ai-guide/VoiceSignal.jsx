/* 说话指示：一排随音量上下跳的竖条（音乐播放器那种），没人说话时整条不渲染。

   高度不能走 React state：音量每帧都在变，setState 会把整页重渲染。
   这里用 rAF 直接写 DOM 的 transform，React 只管「显示 / 隐藏」。*/
import { useEffect, useRef } from "react";

const BARS = 5;

export default function VoiceSignal({ active, levelRef, text = "正在听你说…" }) {
  const box = useRef(null);

  useEffect(() => {
    if (!active) return;
    let raf = 0;
    const tick = () => {
      const el = box.current;
      if (el) {
        // 说话的音量 RMS 通常只有 0.02~0.15，直接当比例用几乎看不出高低差，放大后才跳得明显
        const loud = Math.min(1, (levelRef?.current || 0) * 12);
        const t = performance.now() / 120;
        for (let i = 0; i < el.children.length; i++) {
          // 每根条错开相位，看起来像在「跳」而不是整排一起伸缩
          const wave = 0.45 + 0.55 * Math.abs(Math.sin(t + i * 0.9));
          el.children[i].style.transform = `scaleY(${(0.14 + loud * wave).toFixed(3)})`;
        }
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [active, levelRef]);

  if (!active) return null;
  return (
    <div className="guide-voice-signal" role="status">
      <span className="guide-voice-bars" ref={box}>
        {Array.from({ length: BARS }, (_, i) => <i key={i} />)}
      </span>
      <em>{text}</em>
    </div>
  );
}
